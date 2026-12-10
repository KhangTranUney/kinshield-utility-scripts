#!/usr/bin/env python3
"""Preview or explicitly publish a template-based mobile discussion."""
import argparse
import base64
import copy
import datetime
import html.entities
import json
import os
from pathlib import Path
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
import uuid
import xml.etree.ElementTree as ET

import yaml

ROOT = Path(__file__).resolve().parents[4]
CONFIG = Path(__file__).resolve().parents[1] / 'discussion.yaml'
WIKI = 'https://aottws.atlassian.net/wiki'
TEMPLATE = '1516142636'
PARENT = '1263960150'
SPACE = '1154351164'
AC = 'http://atlassian.com/content'
ET.register_namespace('ac', AC)
ET.register_namespace('ri', 'http://atlassian.com/resource/identifier')
A = '{%s}' % AC


def load_env():
    path = ROOT / '.env'
    if path.exists():
        for line in path.read_text().splitlines():
            if '=' in line and not line.lstrip().startswith('#'):
                key, value = line.split('=', 1)
                os.environ.setdefault(key.strip(), value.strip().strip('"\''))


def request(url, email, token, payload=None):
    auth = base64.b64encode((email + ':' + token).encode()).decode()
    headers = {'Accept': 'application/json'}
    data = None
    if payload is not None:
        headers['Content-Type'] = 'application/json'
        data = json.dumps(payload).encode()
    req = urllib.request.Request(url, headers=headers, data=data)
    req.add_unredirected_header('Authorization', 'Basic ' + auth)
    try:
        with urllib.request.urlopen(req, timeout=30) as response:
            return json.load(response)
    except urllib.error.HTTPError as exc:
        raise ValueError(f'HTTP {exc.code} requesting {url}; creation status may require manual verification' if payload is not None else f'HTTP {exc.code} requesting {url}') from None


def key(value, base):
    if type(value) is int and value > 0:
        return str(value)
    if not isinstance(value, str):
        raise ValueError('Ticket must be a positive Jira ID, key or browse URL')
    value = value.strip()
    if '://' in value:
        u = urllib.parse.urlsplit(value)
        b = urllib.parse.urlsplit(base)
        if u.scheme != 'https' or u.netloc.lower() != b.netloc.lower():
            raise ValueError('Ticket URL must be a canonical Jira browse URL on the configured host')
        match = re.fullmatch(r'/browse/([A-Za-z][A-Za-z0-9_]*-\d+)/?', u.path)
        if not match:
            raise ValueError('Ticket URL must be a canonical Jira browse URL')
        value = match.group(1)
    if value.isdecimal():
        return value
    if not re.fullmatch(r'[A-Za-z][A-Za-z0-9_]*-\d+', value):
        raise ValueError(f'Invalid ticket: {value}')
    return value.upper()


def configuration(base, groups_file=None):
    config = yaml.safe_load(CONFIG.read_text())
    if not isinstance(config, dict) or type(config.get('sprint')) is not int or config['sprint'] < 1:
        raise ValueError('sprint must be a positive integer')
    date = config.get('date')
    if isinstance(date, datetime.date):
        date = date.isoformat()
    if not isinstance(date, str) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}', date):
        raise ValueError('date must use YYYY-MM-DD')
    parsed = datetime.date.fromisoformat(date)
    values = config.get('tickets')
    if not isinstance(values, list) or not values:
        raise ValueError('tickets must be a nonempty list')
    sections = []
    for value in values:
        entries = value.split(',') if isinstance(value, str) else [value]
        sections.append([key(entry, base) for entry in entries])
    groups = config.get('groups')
    if groups_file is not None:
        if groups is not None:
            raise ValueError('Use either groups in discussion.yaml or --groups-file')
        groups = json.loads(groups_file.read_text())
        if groups is None:
            raise ValueError('--groups-file must contain a list of groups')
    if groups is not None:
        if any(len(section) > 1 for section in sections):
            raise ValueError('Use either comma-separated tickets per section or an explicit groups list')
        if not isinstance(groups, list) or not groups:
            raise ValueError('groups must be a nonempty list')
        normalized = []
        for group in groups:
            if not isinstance(group, dict) or not isinstance(group.get('title'), str) or not group['title'].strip() or not isinstance(group.get('tickets'), list) or not group['tickets']:
                raise ValueError('Each group needs a title and nonempty tickets list')
            normalized.append({'title': group['title'].strip(), 'tickets': [key(v, base) for v in group['tickets']]})
        groups = normalized
    title = f"[Mobile] Technical Discussion - Sprint {config['sprint']} - {parsed:%d/%m/%Y}"
    return title, sections, groups


def parse_storage(storage):
    # Confluence storage uses XHTML entities and XML namespace prefixes.
    def entity(match):
        name = match.group(1)
        if name in ('amp', 'lt', 'gt', 'quot', 'apos'):
            return match.group(0)
        code = html.entities.name2codepoint.get(name)
        if code is None:
            raise ValueError('Unknown storage entity: ' + name)
        return f'&#{code};'
    storage = re.sub(r'&([A-Za-z][A-Za-z0-9]+);', entity, storage)
    return ET.fromstring(f'<root xmlns:ac="{AC}" xmlns:ri="http://atlassian.com/resource/identifier">{storage}</root>')


def newid(node):
    for elem in node.iter():
        for attr in list(elem.attrib):
            if attr in ('local-id', A + 'local-id', A + 'macro-id'):
                elem.set(attr, str(uuid.uuid4()))


def empty(node):
    node[:] = []
    node.text = None


def macro_name(node):
    return node.get(A + 'name') if node.tag == A + 'structured-macro' else None


def param(macro, name):
    return next((p for p in macro.findall(A + 'parameter') if p.get(A + 'name') == name), None)


def content(template, groups):
    root = parse_storage(template)
    children = list(root)
    start = next((i for i, n in enumerate(children) if n.tag == 'h2'), None)
    if start is None:
        raise ValueError('Template has no sample section')
    end = next((i for i in range(start + 1, len(children)) if children[i].tag == 'h2'), len(children))
    sample = children[start:end]
    if len(sample) != 6 or sample[1].tag != 'table' or [param(x, 'title').text for x in sample[2:] if macro_name(x) == 'expand'] != ['API', 'BE', 'Android', 'iOS']:
        raise ValueError('Template section shape changed; inspect before continuing')
    for child in children[start:]:
        root.remove(child)
    for number, group in enumerate(groups, 1):
        section = [copy.deepcopy(n) for n in sample]
        for node in section:
            newid(node)
        section[0].text = f"2.{number}. {group['title']}"
        rows = section[1].findall('./tbody/tr')
        if len(rows) != 2 or len(rows[1].findall('td')) != 3:
            raise ValueError('Template table shape changed')
        cells = rows[1].findall('td')
        original = next((m for m in cells[0].iter(A + 'structured-macro') if macro_name(m) == 'jira'), None)
        if original is None:
            raise ValueError('Template Jira macro missing')
        for cell in cells:
            empty(cell)
        for ticket in group['tickets']:
            p = ET.SubElement(cells[0], 'p')
            jira = copy.deepcopy(original)
            newid(jira)
            param(jira, 'key').text = ticket
            p.append(jira)
        ul = ET.SubElement(cells[1], 'ul')
        for role in ('Android', 'iOS', 'BE', 'QA'):
            p = ET.SubElement(ET.SubElement(ul, 'li'), 'p')
            p.text = role + ': '
            ET.SubElement(p, 'code').text = 'TBD'
        ET.SubElement(cells[2], 'p').text = 'TBD'
        for expand in section[2:]:
            body = expand.find(A + 'rich-text-body')
            if body is None:
                raise ValueError('Template expand body missing')
            if param(expand, 'title').text == 'API':
                api_list = body.find('ul')
                if api_list is None:
                    raise ValueError('Template API list missing')
                empty(api_list)
                ET.SubElement(ET.SubElement(api_list, 'li'), 'p').text = 'TBD'
                for child in list(body):
                    if child is not api_list:
                        body.remove(child)
            else:
                # Preserve heading/list/status shapes, but clear sample assessments and breakdown.
                lists = body.findall('ol')
                if len(lists) != 2:
                    raise ValueError('Template impact or breakdown shape changed')
                for status in lists[0].iter(A + 'structured-macro'):
                    if macro_name(status) == 'status':
                        param(status, 'title').text = 'TBD'
                        colour = param(status, 'colour')
                        if colour is not None:
                            status.remove(colour)
                empty(lists[1])
                ET.SubElement(ET.SubElement(lists[1], 'li'), 'p').text = 'TBD'
        root.extend(section)
    output = ''.join(ET.tostring(n, encoding='unicode') for n in root)
    validate(output, groups)
    return output


def validate(storage, groups):
    root = parse_storage(storage)
    children = list(root)
    if [n.text for n in children if n.tag == 'h1'][:2] != ['1. Purpose', '2. Discussion Details'] or not any(n.tag == 'h3' and n.text == 'Definition' for n in children):
        raise ValueError('Static template sections are missing')
    definition_index = next(i for i, n in enumerate(children) if n.tag == 'h3' and n.text == 'Definition')
    definition = children[definition_index + 1] if definition_index + 1 < len(children) else None
    if definition is None or definition.tag != 'ol' or len(definition.findall('./li')) != 2 or [len(n.findall('./ol/li')) for n in definition.findall('./li')] != [4, 4]:
        raise ValueError('Definition lists are missing or incomplete')
    headings = [n.text for n in children if n.tag == 'h2']
    expected = [f"2.{i}. {g['title']}" for i, g in enumerate(groups, 1)]
    if headings != expected:
        raise ValueError('Readback section titles or order differ')
    for idx, heading in enumerate(n for n in children if n.tag == 'h2'):
        start = children.index(heading)
        chunk = children[start + 1:start + 6]
        if len(chunk) != 5 or chunk[0].tag != 'table' or [param(x, 'title').text for x in chunk[1:] if macro_name(x) == 'expand'] != ['API', 'BE', 'Android', 'iOS']:
            raise ValueError('Readback section formatting differs')
        headers = [''.join(n.itertext()).strip() for n in chunk[0].findall('./tbody/tr/th')]
        if headers != ['Tickets', 'Draft Estimation (man-day)', 'Remark']:
            raise ValueError('Readback table headers differ')
        rows = chunk[0].findall('./tbody/tr')
        cells = rows[1].findall('td') if len(rows) == 2 else []
        if len(cells) != 3 or ''.join(cells[2].itertext()).strip() != 'TBD' or [''.join(n.itertext()).strip() for n in cells[1].findall('./ul/li')] != ['Android: TBD', 'iOS: TBD', 'BE: TBD', 'QA: TBD']:
            raise ValueError('Readback table data differs')
        api_body = chunk[1].find(A + 'rich-text-body')
        if api_body is None or [''.join(n.itertext()).strip() for n in api_body.findall('./ul/li')] != ['TBD']:
            raise ValueError('Readback API placeholder differs')
        for platform in chunk[2:]:
            body = platform.find(A + 'rich-text-body')
            if body is None or [n.text.strip() for n in body.findall('h4')] != ['Change Impact', 'Draft Task Breakdown']:
                raise ValueError('Readback platform formatting differs')
            lists = body.findall('ol')
            if len(lists) != 2 or len(lists[0].findall('li')) != 2 or [''.join(n.itertext()).strip() for n in lists[1].findall('li')] != ['TBD']:
                raise ValueError('Readback platform impact or breakdown differs')
            statuses = [param(m, 'title') for m in lists[0].iter(A + 'structured-macro') if macro_name(m) == 'status']
            if len(statuses) != 2 or any(p is None or p.text != 'TBD' for p in statuses):
                raise ValueError('Readback platform impact placeholders differ')
        macros = [m for m in chunk[0].iter(A + 'structured-macro') if macro_name(m) == 'jira']
        if any(param(m, 'server') is None or param(m, 'server').text != 'System Jira' or param(m, 'serverId') is None or param(m, 'serverId').text != '2354ed1f-88ce-3973-9b14-cca8509225c8' for m in macros):
            raise ValueError('Readback Jira server parameters differ')
        keys = [param(m, 'key').text for m in macros]
        if keys != groups[idx]['tickets']:
            raise ValueError('Readback Jira macros differ')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('action', choices=['summaries', 'preview', 'publish'])
    parser.add_argument('--groups-file', type=Path)
    args = parser.parse_args()
    load_env()
    required = ['JIRA_BASE_URL', 'JIRA_EMAIL', 'JIRA_API_TOKEN']
    if args.action != 'summaries':
        required.extend(['CONFLUENCE_EMAIL', 'CONFLUENCE_TOKEN'])
    if any(not os.environ.get(k) for k in required):
        raise ValueError('Missing required Jira or Confluence credentials in .env')
    base = os.environ['JIRA_BASE_URL'].rstrip('/')
    if urllib.parse.urlsplit(base).scheme != 'https':
        raise ValueError('JIRA_BASE_URL must use HTTPS')
    title, sections, groups = configuration(base, args.groups_file)
    keys = list(dict.fromkeys(k for section in sections for k in section))
    jira_auth = (os.environ['JIRA_EMAIL'], os.environ['JIRA_API_TOKEN'])
    summaries = {}
    for k in keys:
        issue = request(base + '/rest/api/3/issue/' + k + '?fields=summary', *jira_auth)
        canonical = issue.get('key', '').upper()
        if not re.fullmatch(r'[A-Z][A-Z0-9_]*-\d+', canonical) or (not k.isdecimal() and canonical != k) or not issue.get('fields', {}).get('summary'):
            raise ValueError('Jira did not return expected issue and summary for ' + k)
        summaries[k] = (canonical, issue['fields']['summary'])
    aliases = {k: value[0] for k, value in summaries.items()}
    aliases.update({value[0]: value[0] for value in summaries.values()})
    canonical_summaries = {value[0]: value[1] for value in summaries.values()}
    keys = list(dict.fromkeys(aliases[k] for k in keys))
    if groups is not None:
        for group in groups:
            try:
                group['tickets'] = [aliases[k] for k in group['tickets']]
            except KeyError:
                raise ValueError('Group ticket must also appear in tickets') from None
        flattened = [k for group in groups for k in group['tickets']]
        if len(flattened) != len(keys) or set(flattened) != set(keys):
            raise ValueError('groups must contain every unique ticket exactly once')
        order = {k: i for i, k in enumerate(keys)}
        if any([order[k] for k in g['tickets']] != sorted(order[k] for k in g['tickets']) for g in groups) or [order[g['tickets'][0]] for g in groups] != sorted(order[g['tickets'][0]] for g in groups):
            raise ValueError('groups and their tickets must follow original ticket order')
    summaries = canonical_summaries
    if args.action == 'summaries':
        print(json.dumps({
            'title': title,
            'tickets': [{'key': k, 'summary': summaries[k]} for k in keys],
        }, ensure_ascii=False))
        return
    if groups is None:
        groups = []
        remaining = set(keys)
        for section in sections:
            tickets = []
            for entry in section:
                canonical = aliases[entry]
                if canonical in remaining:
                    remaining.remove(canonical)
                    tickets.append(canonical)
            if tickets:
                groups.append({'title': summaries[tickets[0]], 'tickets': tickets})
    wiki_auth = (os.environ['CONFLUENCE_EMAIL'], os.environ['CONFLUENCE_TOKEN'])
    template = request(WIKI + '/api/v2/pages/' + TEMPLATE + '?body-format=storage', *wiki_auth)
    storage = content(template['body']['storage']['value'], groups)
    print('Title:', title)
    for i, group in enumerate(groups, 1):
        print(f"2.{i}. {group['title']}")
        for k in group['tickets']:
            print(f'  {k}: {summaries[k]}')
    print('Storage and ticket validation passed.')
    if args.action == 'preview':
        return
    query = urllib.parse.urlencode({'spaceKey': 'SAFENEST', 'title': title, 'type': 'page', 'limit': 1})
    existing = request(WIKI + '/rest/api/content?' + query, *wiki_auth)
    if existing.get('results'):
        raise ValueError('A page with this title already exists in SAFENEST; no page created')
    payload = {'spaceId': SPACE, 'status': 'current', 'title': title, 'parentId': PARENT, 'body': {'representation': 'storage', 'value': storage}}
    page = request(WIKI + '/api/v2/pages', *wiki_auth, payload)
    page_id = page['id']
    print('Created:', WIKI + '/spaces/SAFENEST/pages/' + page_id, '(verify manually if readback fails)')
    readback = request(WIKI + '/api/v2/pages/' + page_id + '?body-format=storage', *wiki_auth)
    if str(readback.get('parentId')) != PARENT or str(readback.get('spaceId')) != SPACE or readback.get('title') != title:
        raise ValueError('Created page parent or title differs; inspect page ' + page_id)
    validate(readback['body']['storage']['value'], groups)
    print('Verified:', WIKI + '/spaces/SAFENEST/pages/' + page_id)


if __name__ == '__main__':
    try:
        main()
    except (ValueError, KeyError, OSError, yaml.YAMLError, ET.ParseError) as exc:
        print('ERROR:', exc, file=sys.stderr)
        sys.exit(1)
