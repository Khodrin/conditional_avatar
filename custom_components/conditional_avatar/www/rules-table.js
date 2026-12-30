/**
 * Rules table for the options dialog.
 *
 * Home Assistant renders a form field of type "conditional_avatar_rules" as
 * <ha-selector-conditional_avatar_rules>. Choosing a menu item sets the field's
 * value to {action, index} and submits the form; the options flow does the rest.
 */
const TAG = "ha-selector-conditional_avatar_rules";

const LABELS = {
  picture: "Picture",
  name: "Name",
  text: "Text",
  actions: "Actions",
  edit: "Edit",
  move_up: "Move up",
  move_down: "Move down",
  delete: "Delete",
};

const DOTS =
  "M12,16A2,2 0 0,1 14,18A2,2 0 0,1 12,20A2,2 0 0,1 10,18A2,2 0 0,1 12,16M12,10A2,2 0 0,1 14,12A2,2 0 0,1 12,14A2,2 0 0,1 10,12A2,2 0 0,1 12,10M12,4A2,2 0 0,1 14,6A2,2 0 0,1 12,8A2,2 0 0,1 10,6A2,2 0 0,1 12,4Z";

const STYLE = `
  :host { display: block; color: var(--primary-text-color); }
  table { width: 100%; border-collapse: collapse; }
  th {
    text-align: start; font-size: 12px; font-weight: 500;
    color: var(--secondary-text-color);
  }
  th, td { padding: 8px; border-bottom: 1px solid var(--divider-color); }
  td { overflow-wrap: anywhere; }
  tbody tr:last-child td { border-bottom: none; }
  .picture { width: 48px; }
  .name { min-width: 80px; }
  .actions { width: 40px; padding-inline: 0; text-align: end; }
  img {
    display: block; width: 48px; height: 48px; object-fit: contain;
    border-radius: 4px; background: var(--secondary-background-color);
  }
  img.broken { visibility: hidden; }
  .empty { color: var(--secondary-text-color); }
  button { font: inherit; color: inherit; background: none; border: none; cursor: pointer; }
  .dots {
    width: 40px; height: 40px; padding: 8px; border-radius: 50%;
    color: var(--secondary-text-color);
  }
  .dots svg { display: block; width: 24px; height: 24px; fill: currentColor; }
  button:hover:not(:disabled), button:focus-visible {
    background: var(--secondary-background-color);
  }
  button:focus-visible { outline: 2px solid var(--primary-color); outline-offset: -2px; }
  .menu {
    position: fixed; inset: auto; margin: 0; padding: 8px 0; border: none;
    min-width: 160px; border-radius: 8px; color: var(--primary-text-color);
    background: var(--card-background-color, #fff);
    box-shadow: 0 2px 12px rgba(0, 0, 0, 0.35);
  }
  .menu button { display: block; width: 100%; padding: 10px 16px; text-align: start; }
  .menu button:disabled { opacity: 0.4; cursor: default; }
  .menu .delete { color: var(--error-color); }
`;

const el = (tag, props = {}, ...children) => {
  const node = Object.assign(document.createElement(tag), props);
  node.append(...children);
  return node;
};

class ConditionalAvatarRulesTable extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    // Enter would bubble up to the dialog and submit it.
    this.addEventListener("keydown", (ev) => {
      if (ev.key === "Enter") ev.stopPropagation();
    });
  }

  connectedCallback() {
    // Values set before this script had loaded hide the class' accessors.
    for (const prop of ["selector", "localizeValue"]) {
      if (Object.hasOwn(this, prop)) {
        const value = this[prop];
        delete this[prop];
        this[prop] = value;
      }
    }
  }

  set selector(value) {
    if (value === this._selector) return;
    this._selector = value;
    this._render();
  }

  get selector() {
    return this._selector;
  }

  set localizeValue(value) {
    const first = !this._localize;
    this._localize = value;
    if (first) this._render();
  }

  get localizeValue() {
    return this._localize;
  }

  _label(key) {
    return this._localize?.(`rules_table.options.${key}`) || LABELS[key];
  }

  _render() {
    const rules = this._selector?.conditional_avatar_rules?.rules;
    if (!rules) return;

    const head = el("tr");
    for (const key of ["picture", "name", "text"]) {
      head.append(el("th", { scope: "col", textContent: this._label(key) }));
    }
    head.append(
      el("th", { scope: "col", className: "actions", ariaLabel: this._label("actions") })
    );

    this._menu = el("div", { className: "menu", popover: "auto", role: "menu" });
    this._menu.addEventListener("keydown", (ev) => this._menuKey(ev));

    this.shadowRoot.replaceChildren(
      el("style", { textContent: STYLE }),
      el(
        "table",
        {},
        el("thead", {}, head),
        el("tbody", {}, ...rules.map((rule, i) => this._row(rule, i, rules.length)))
      ),
      this._menu
    );
  }

  _row(rule, index, count) {
    const img = el("img", { alt: "" });
    img.addEventListener("error", () => img.classList.add("broken"));
    img.src = rule.picture;

    const dots = el("button", {
      type: "button",
      className: "dots",
      ariaLabel: `${this._label("actions")}: ${rule.name}`,
      ariaHasPopup: "menu",
    });
    dots.innerHTML = `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="${DOTS}"/></svg>`;
    dots.addEventListener("click", () => this._openMenu(dots, index, count));

    return el(
      "tr",
      {},
      el("td", { className: "picture" }, img),
      el("td", { className: "name", textContent: rule.name }),
      rule.text
        ? el("td", { textContent: rule.text })
        : el("td", { className: "empty", textContent: "–" }),
      el("td", { className: "actions" }, dots)
    );
  }

  _openMenu(anchor, index, count) {
    const item = (action, disabled = false) => {
      const button = el("button", {
        type: "button",
        className: action,
        role: "menuitem",
        textContent: this._label(action),
        disabled,
      });
      button.addEventListener("click", () => {
        this._menu.hidePopover();
        this._submit(action, index);
      });
      return button;
    };
    this._menu.replaceChildren(
      item("edit"),
      item("move_up", index === 0),
      item("move_down", index === count - 1),
      item("delete")
    );
    this._menu.showPopover();

    // Below the button and aligned to its right edge; above if there is no room.
    const at = anchor.getBoundingClientRect();
    const { width, height } = this._menu.getBoundingClientRect();
    const below = at.bottom + height <= window.innerHeight;
    const left = Math.min(at.right - width, window.innerWidth - width - 8);
    this._menu.style.left = `${Math.max(8, left)}px`;
    this._menu.style.top = `${below ? at.bottom : Math.max(8, at.top - height)}px`;
    this._menu.querySelector("button").focus();
  }

  _menuKey(ev) {
    if (ev.key === "Escape") {
      // Close only the menu, not the dialog.
      ev.preventDefault();
      ev.stopPropagation();
      this._menu.hidePopover();
      return;
    }
    const step = { ArrowDown: 1, ArrowUp: -1 }[ev.key];
    if (!step) return;
    ev.preventDefault();
    const items = [...this._menu.querySelectorAll("button:enabled")];
    const next = items.indexOf(this.shadowRoot.activeElement) + step;
    items[(next + items.length) % items.length].focus();
  }

  _submit(action, index) {
    if (this.disabled) return; // a previous action is still being processed
    this.dispatchEvent(
      new CustomEvent("value-changed", {
        bubbles: true,
        composed: true,
        detail: { value: { action, index } },
      })
    );
    let form = this;
    while (form && form.localName !== "step-flow-form") {
      form = form.parentNode ?? form.host;
    }
    if (typeof form?.submit === "function") {
      form.submit();
    } else {
      // Older frontends have no submit(), but the form submits on Enter.
      form?.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter" }));
    }
  }
}

if (!customElements.get(TAG)) {
  customElements.define(TAG, ConditionalAvatarRulesTable);
}
