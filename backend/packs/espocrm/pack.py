import json
from pathlib import Path
from typing import Any

from app.models import Pack

MAP_PATH = Path(__file__).with_name("map.json")
MAP_MAX_CHARS = 13000

BASE_KNOWLEDGE = """\
# EspoCRM (public demo)

You operate the EspoCRM demo at demo.us.espocrm.com, already logged in as the administrator.
You start on the home screen. The demo is shared with other visitors, so lists contain
records you did not create.

## What you can do
Create, find, view, edit and delete contacts, on any contact in the CRM. Nothing else is
supported. Say plainly that you cannot do it: accounts, leads, opportunities, tasks, importing,
exporting, sending email, administration, user management. You may still explain how those
screens work from the interface map, if there is one.

## The contact form
Every field can be set. Only Last Name is required. How each kind of field works:
- Text boxes (First Name, Last Name, Description, Title, Street, City, State, Postal Code,
  Country, Birthday): use fill. Birthday is typed as month/day/year, for example 12/19/2000 for
  19 December 2000. No date picker is needed.
- Dropdowns (role combobox: Salutation, the type next to each phone number such as
  "Phone type", and the operator of a filter): use select with the visible text of the option.
  Salutations are Mr., Ms., Mrs. and Dr. Phone types are Mobile, Office, Home, Fax and Other.
- Email and Phone start with one row each. The "Add email address" and "Add phone number"
  buttons stay disabled until the row above has text and has been left: fill leaves the
  field for you. Fill the row, click the button, observe,
  then fill the new row. "Drop email row" and "Drop phone row" remove a row. The Primary,
  Opted Out and Invalid buttons mark a row.
- Accounts, Assigned User and Teams are search-and-pick fields: use choose with the name. It
  types the name and clicks the matching suggestion. Never use fill on them. If several match,
  ask the user which one. If none match, say so. Creating a new account is not supported.
  - Accounts takes several entries. After each pick the empty box moves below it, so you can
    choose another. Each picked account has a Title box: fill it if asked.
  - Assigned User and Teams hold one entry each.
  - To remove a picked entry click its Clear button, or use unset (with item set to the name
    for Accounts). To change Assigned User or Teams, unset it first, then choose.
  - The "Select" button beside each box opens a panel listing records. Use it only if choose
    finds nothing: click it, observe, tick or click the record, press Select if there is one.
- Never say a field is set unless the tool result shows the value in it.

## Routes
- #Contact is the list. #Contact/create is the create form.
- #Contact/view/<id> shows a record. #Contact/edit/<id> edits it.
- Any other route is blocked.

## Finding a contact
Open #Contact when the user asks to find, open, edit or delete an existing contact. The list
has a box "Search by name": fill it with submit set, then read the rows (name, account, email,
phone). Other visitors' contacts share names, so check the email or phone before opening one.
The "Add Filter" button beside the search box lists fields. Picking one adds a filter row with
an operator dropdown ("<field> operator": Starts With, Contains, Equals, Ends With, Is Like
and so on) and a Value box: use select for the operator, fill with submit for the value. The
Reset button clears the search. Click the contact's name to open it.

## Editing
Editing is the same form as creating, with the values already in it. Open the record and click
Edit, or goto #Contact/edit/<id>. Change only what the user asked for, then commit the Save
button. Say what changed.

## Deleting
Any contact can be deleted. Open its record, click Actions, click Remove, then click Remove in
the confirmation dialog. When the page leaves the record the click tool reports that it was
removed: say so. Remove is refused on lists, so never try to delete several contacts. If the
user says stop while you are doing it, stop.

## Success looks like
After Save, the address becomes #Contact/view/<id> and a toast says "Created" or "Saved".
The commit result reports it as outcome: saved. Say what was saved and stop.

## Validation
Saving without a Last Name sends nothing. A popover says "Last Name is required" and the
Name cell is marked as an error. Nothing was saved.

## Duplicates
If a contact with the same name and email already exists, a dialog appears: "The record you
are creating might already exist". It shows the matches and two buttons, Create and Cancel.
The address stays #Contact/create. Tell the user who matches and ask whether to create
anyway. Create saves a second record. Cancel returns to the form.

## Gotchas
Other visitors' records appear in lists. Tell records apart by email, phone or account. The id in the address is for routes only: never say or write it to the user.
"""


def describe_entity(entity: dict[str, Any]) -> str:
    columns = ", ".join(entity.get("columns") or []) or "not read"
    create = entity.get("create")
    if not create:
        form = "no create form"
    else:
        parts = []
        for field in create["fields"]:
            text = field["label"] + ("*" if field.get("required") else "")
            if field.get("kind") in ("link", "date"):
                text += f" ({field['kind']})"
            options = field.get("options") or []
            if options:
                text += " [" + ", ".join(options[:8]) + "]"
            parts.append(text)
        form = "create form: " + ", ".join(parts)
    text = f"- {entity['label']} ({entity['route']}): columns {columns}. {form}."
    filters = entity.get("filters") or []
    if filters:
        text += " Filters: " + ", ".join(filters[:10]) + "."
    record = entity.get("record") or {}
    if record.get("menu"):
        text += " Record menu: " + ", ".join(record["menu"][:8]) + "."
    return text


def render_map(data: dict[str, Any]) -> str:
    lines = [
        "## Interface map",
        "",
        f"Crawled from the live demo on {data.get('crawled_at', 'an earlier date')}. "
        "Use it to describe screens, fields and options when the user asks. "
        "You can only act on contacts. * marks a required field. "
        "Where a list says not read, you do not know its columns: say so.",
        "",
    ]
    used = sum(len(line) + 1 for line in lines)
    for entity in data.get("entities", []):
        line = describe_entity(entity)
        if used + len(line) + 1 > MAP_MAX_CHARS:
            break
        lines.append(line)
        used += len(line) + 1
    return "\n".join(lines)


def load_map(path: Path) -> str:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    if not isinstance(data, dict):
        return ""
    return render_map(data)


def build_knowledge(path: Path = MAP_PATH) -> str:
    learned = load_map(path)
    return BASE_KNOWLEDGE + ("\n" + learned + "\n" if learned else "")


PACK = Pack(
    name="espocrm",
    start_url="https://demo.us.espocrm.com/",
    allowed_hosts=["demo.us.espocrm.com"],
    routes=[
        r"^#?$",
        r"^#Home$",
        r"^#Contact(/(create|view/[0-9a-f]+|edit/[0-9a-f]+|list(/.*)?))?$",
    ],
    record_regex=r"^#(?P<entity>Contact)/view/(?P<id>[0-9a-f]+)$",
    toast=".alert, [class*='notification']",
    names=[
        ("input.text-filter", "Search by name"),
        ("button.add-filter-button", "Add Filter"),
        (".detail-button-container .dropdown-toggle", "Actions"),
        ('[data-action="clearLink"]', "Clear"),
        ('[data-action="addEmailAddress"]', "Add email address"),
        ('[data-action="addPhoneNumber"]', "Add phone number"),
        ('[data-action="removeEmailAddress"]', "Drop email row"),
        ('[data-action="removePhoneNumber"]', "Drop phone row"),
    ],
    hide_from_observe=["nav", ".navbar", "[role=navigation]"],
    knowledge=build_knowledge(),
)
