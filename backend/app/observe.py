from dataclasses import dataclass, field
from typing import Any, Literal

from playwright.async_api import Locator, Page

from app.models import Pack

Scope = Literal["main", "modal", "page"]
MAX_CONTROLS = 120
MAX_TEXT_CHARS = 2000
MAX_ROWS = 10


class RefNotFoundError(Exception):
    def __init__(self) -> None:
        super().__init__("ref not found, call observe")


OBSERVE_JS = r"""
(opts) => {
  const PUA = /[\uE000-\uF8FF]/g;
  const clean = (s) => (s || '').replace(PUA, '').replace(/\s+/g, ' ').trim();
  const clip = (s, n) => (s.length > n ? s.slice(0, n - 1) + '…' : s);
  const visible = (el) => {
    if (!el.getClientRects().length) return false;
    const cs = getComputedStyle(el);
    return cs.visibility !== 'hidden' && cs.display !== 'none';
  };
  const excluded = (el) => opts.exclude.some((sel) => el.closest(sel));
  const all = (sel, root) => Array.from(root.querySelectorAll(sel)).filter(visible);

  const modal = all(opts.selectors.modal, document)[0] || null;
  let scope = opts.scope;
  let root = document.body;
  if (scope === 'modal' || (scope === 'main' && modal)) {
    root = modal;
    scope = 'modal';
  }
  const useExclude = scope === 'main';
  const out = {
    url: location.pathname + location.search + location.hash,
    hash: location.hash,
    title: document.title,
    scope,
    modalOpen: !!modal,
    controls: [],
    truncated: 0,
    headings: [],
    toasts: [],
    popovers: [],
    modal: modal ? clip(clean(modal.innerText), 400) : null,
    text: '',
  };
  if (!root) return out;

  const popoverTexts = all(opts.selectors.popover, document).map((p) => clean(p.innerText));
  const FIELD = /^(input|select|textarea)$/;

  const dropdownOf = (el) => (el.tagName === 'INPUT' ? el.closest('.selectize-control') : null);

  const roleOf = (el) => {
    const explicit = el.getAttribute('role');
    if (explicit) return explicit;
    const tag = el.tagName.toLowerCase();
    if (dropdownOf(el)) return 'combobox';
    if (tag === 'a') return 'link';
    if (tag === 'button') return 'button';
    if (tag === 'select') return 'combobox';
    if (tag === 'textarea') return 'textbox';
    const type = (el.getAttribute('type') || 'text').toLowerCase();
    if (type === 'checkbox' || type === 'radio') return type;
    if (type === 'submit' || type === 'button') return 'button';
    if (type === 'search') return 'searchbox';
    return 'textbox';
  };

  const cellOf = (el) => el.closest('.cell, .form-group');
  const cellLabel = (el) => {
    const cell = cellOf(el);
    const label = cell && cell.querySelector('label, .control-label');
    return label ? clean(label.textContent) : '';
  };

  const dropdownName = (control) => {
    const select = control.previousElementSibling;
    const key = select
      ? select.getAttribute('data-name') || select.getAttribute('data-property-type') || ''
      : '';
    const label = cellLabel(control).replace(/\s*\*$/, '');
    if (/^salutation/i.test(key)) return 'Salutation';
    if (key === 'type') return label + ' type';
    if (control.classList.contains('search-type')) return label + ' operator';
    return label || key;
  };

  const nameOf = (el, tag) => {
    const hint = opts.names.find((pair) => el.matches(pair[0]));
    if (hint) return hint[1];
    const control = dropdownOf(el);
    if (control) return dropdownName(control);
    const aria = clean(el.getAttribute('aria-label'));
    if (aria) return aria;
    if (!FIELD.test(tag)) {
      const text = clip(clean(el.innerText), 80);
      if (text) return text;
    }
    const direct = clean(el.getAttribute('title')) || clean(el.getAttribute('placeholder'));
    if (direct) return direct;
    if (el.labels && el.labels.length) {
      const l = clean(el.labels[0].textContent);
      if (l) return l;
    }
    if (FIELD.test(tag)) {
      const l = cellLabel(el);
      if (l) return l;
    }
    const inner = clean(tag === 'input' ? el.value : el.innerText);
    if (inner) return clip(inner, 80);
    return clean(el.getAttribute('data-name')) || clean(el.getAttribute('data-action'));
  };

  const SELECTOR =
    'a[href], button, input:not([type=hidden]), select, textarea, [role=button], [role=tab]';
  const refs = (window.__agent && window.__agent.nextRef) || null;
  const candidates = Array.from(root.querySelectorAll(SELECTOR)).filter(
    (el) => visible(el) && !(useExclude && excluded(el)),
  );
  const seen = new Map();
  for (const el of candidates) {
    if (out.controls.length >= opts.maxControls) {
      out.truncated += 1;
      continue;
    }
    const tag = el.tagName.toLowerCase();
    let ref = el.getAttribute('data-aref');
    if (!ref) {
      ref = String(refs ? refs() : out.controls.length + 1);
      el.setAttribute('data-aref', ref);
    }
    const role = roleOf(el);
    let name = nameOf(el, tag);
    const key = role + '|' + name;
    const count = (seen.get(key) || 0) + 1;
    seen.set(key, count);
    if (count > 1) name = name + ' #' + count;
    const group = FIELD.test(tag) ? cellLabel(el) : '';
    const type = (el.getAttribute('type') || '').toLowerCase();
    let value;
    const control = dropdownOf(el);
    if (control) {
      const item = control.querySelector('.item');
      value = item ? clean(item.textContent) : '';
    } else if (tag === 'select') {
      const o = el.options[el.selectedIndex];
      value = o ? clean(o.text) : '';
    } else if (FIELD.test(tag) && type !== 'checkbox' && type !== 'radio') {
      value = type === 'password' ? (el.value ? '***' : '') : clip(el.value || '', 120);
    }
    const inError = !!el.closest(opts.selectors.field_error);
    const ctl = { ref: Number(ref), role, name };
    if (group && group !== name) ctl.group = group;
    if (value) ctl.value = value;
    if (type === 'checkbox' || type === 'radio') ctl.checked = !!el.checked;
    if (el.disabled) ctl.disabled = true;
    if (
      el.required ||
      el.getAttribute('aria-required') === 'true' ||
      (FIELD.test(tag) && !control && group.includes('*'))
    ) {
      ctl.required = true;
    }
    if (inError) ctl.error = popoverTexts.filter(Boolean).join(' / ') || 'invalid';
    if (tag === 'select') {
      ctl.options = Array.from(el.options).slice(0, 12).map((o) => clean(o.text));
    }
    out.controls.push(ctl);
  }

  out.headings = all('h1, h2, h3, h4', root)
    .filter((h) => !(useExclude && excluded(h)))
    .map((h) => clip(clean(h.innerText), 120))
    .filter(Boolean)
    .slice(0, 8);
  out.toasts = all(opts.selectors.toast, document).map((t) => clip(clean(t.innerText), 160));
  out.popovers = popoverTexts.filter(Boolean).slice(0, 5);

  const SKIP = /^(script|style|noscript|svg|select|textarea|input|button|option)$/;
  const isBlock = (el) => !/^inline/.test(getComputedStyle(el).display);
  const lines = [];
  let used = 0;
  const push = (line) => {
    const t = clean(line);
    if (!t || used > opts.maxText) return;
    lines.push(t);
    used += t.length + 1;
  };
  const rowsOf = (rows, cellsOf) => {
    rows = rows.filter(visible);
    rows.slice(0, opts.maxRows).forEach((r) => {
      push(cellsOf(r).filter(visible).map((c) => clean(c.innerText)).filter(Boolean).join(' | '));
    });
    if (rows.length > opts.maxRows) push('+' + (rows.length - opts.maxRows) + ' more');
  };
  const walk = (node) => {
    if (used > opts.maxText) return;
    if (node.nodeType === 3) {
      push(node.textContent);
      return;
    }
    if (node.nodeType !== 1) return;
    const tag = node.tagName.toLowerCase();
    if (SKIP.test(tag) || !visible(node) || (useExclude && excluded(node))) return;
    if (tag === 'table') {
      return rowsOf(Array.from(node.querySelectorAll('tr')), (r) => Array.from(r.children));
    }
    if (tag === 'ul' || tag === 'ol') {
      return rowsOf(Array.from(node.children), (li) => [li]);
    }
    if (isBlock(node)) {
      let buffer = '';
      for (const child of node.childNodes) {
        if (child.nodeType === 3) buffer += child.textContent;
        else if (child.nodeType === 1 && !isBlock(child)) {
          const childTag = child.tagName.toLowerCase();
          if (!SKIP.test(childTag) && visible(child)) buffer += ' ' + child.innerText;
        } else {
          push(buffer);
          buffer = '';
          walk(child);
        }
      }
      push(buffer);
      return;
    }
    node.childNodes.forEach(walk);
  };
  walk(root);
  out.text = clip(lines.join('\n'), opts.maxText);
  return out;
}
"""


@dataclass
class Observation:
    data: dict[str, Any]
    rendered: str = field(default="")

    @property
    def controls(self) -> list[dict[str, Any]]:
        controls: list[dict[str, Any]] = self.data["controls"]
        return controls


def _quote(value: object) -> str:
    return '"' + str(value).replace('"', "'") + '"'


def render_control(control: dict[str, Any]) -> str:
    parts = [f"[{control['ref']}] {control['role']} {_quote(control['name'])}"]
    if "group" in control:
        parts.append(f"group={_quote(control['group'])}")
    if "value" in control:
        parts.append(f"value={_quote(control['value'])}")
    if "checked" in control:
        parts.append("checked" if control["checked"] else "unchecked")
    if control.get("disabled"):
        parts.append("disabled")
    if control.get("required"):
        parts.append("required")
    if "error" in control:
        parts.append(f"error={_quote(control['error'])}")
    if "options" in control:
        parts.append("options=" + _quote(" | ".join(control["options"])))
    return " ".join(parts)


def render(data: dict[str, Any]) -> str:
    lines = [f"Page: {data.get('title', '')} ({data.get('url', '')})".rstrip()]
    if data.get("headings"):
        lines.append("Headings: " + " / ".join(data["headings"]))
    for toast in data.get("toasts", []):
        lines.append(f"Toast: {_quote(toast)}")
    for popover in data.get("popovers", []):
        lines.append(f"Popover: {_quote(popover)}")
    if data.get("modal"):
        lines.append(f"Modal open: {data['modal']}")
    controls = data.get("controls", [])
    suffix = f", {data['truncated']} more not shown" if data.get("truncated") else ""
    lines.append(f"Controls ({data.get('scope', 'main')}, {len(controls)}{suffix}):")
    lines.extend(render_control(c) for c in controls)
    if data.get("text"):
        lines.append("Text:")
        lines.append(data["text"])
    return "\n".join(lines)


async def observe(page: Page, pack: Pack, scope: Scope = "main") -> Observation:
    options = {
        "scope": scope,
        "exclude": pack.hide_from_observe,
        "selectors": {
            "toast": pack.toast,
            "popover": pack.popover,
            "modal": pack.modal,
            "field_error": pack.field_error,
        },
        "names": pack.names,
        "maxControls": MAX_CONTROLS,
        "maxText": MAX_TEXT_CHARS,
        "maxRows": MAX_ROWS,
    }
    data: dict[str, Any] = await page.evaluate(OBSERVE_JS, options)
    return Observation(data=data, rendered=render(data))


def locate_ref(page: Page, ref: int) -> Locator:
    if not isinstance(ref, int) or isinstance(ref, bool) or ref < 0:
        raise RefNotFoundError
    return page.locator(f'[data-aref="{ref}"]')
