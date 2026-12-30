# Conditional Avatar

[![hacs_badge](https://img.shields.io/badge/HACS-Custom-orange.svg)](https://github.com/hacs/integration)

A Home Assistant helper that creates **image entities whose picture changes based on conditions** — e.g. a portrait that shows *home / away / asleep*, a house picture for day and night, or a washing-machine icon that switches while it's running.

Each avatar is an `image.*` entity, so it works in the Picture Entity card, Picture Glance, notifications and more. It comes with a **text entity** (`sensor.*_text`) whose state follows the same rules, e.g. *At home / Out / Sleeping*.

## Installation via HACS

1. In HACS, open the three-dot menu → **Custom repositories**.
2. Add `https://github.com/Khodrin/conditional_avatar` with category **Integration**.
3. Search for **Conditional Avatar**, download it and **restart Home Assistant**.
4. **Settings → Devices & services → Add integration → Conditional Avatar**. Each avatar appears on the Integrations page as an entry with one device, one `image` entity and one text `sensor` entity.

### Manual installation
Copy `custom_components/conditional_avatar` into `<config>/custom_components/` and restart.

## Usage

Create an avatar with a name, a default image and an optional default text, then click **Configure** on it. The first page shows the current default image and text and lets you manage rules:

- **Add a rule** – (1) name and **conditions** using the same visual editor as automations (State, Numeric state, Time, Sun, Zone, Template, And/Or/Not …), (2) the image and an optional text. All conditions of a rule must pass.
- **Edit, reorder or delete a rule** – a table with the picture, name and text of every rule. The ⋮ menu of a row offers Edit / Move up / Move down / Delete.
- **Change default image and text**
- **Done** – closes the dialog. Every change (add, edit, move, delete, defaults) is saved and applied immediately.

Rules are evaluated top to bottom; **the first rule whose conditions pass wins**, otherwise the default image and text are shown. Both update instantly when an entity or template used in a condition changes; time/sun conditions are re-checked every minute.

## Text entity

- Its state is the text of the active rule, or the default text if no rule matches or the matching rule has no text. If that is empty too, the state is `unknown`.
- Texts are set in the avatar's dialog and can be up to 255 characters long (Home Assistant's limit for states).
- Avatars created before this feature get the entity automatically; add texts via **Configure**.

## Troubleshooting

- If the rules table stays empty, reload the browser page (or restart the companion app) once so that it picks up the table's script.
- The image entity's attributes show `active_rule` and, if a rule's conditions could not be loaded, `invalid_rules`; the reason is logged as *Skipping rule …*.
- For details of every picture change enable debug logging:
  ```yaml
  logger:
    logs:
      custom_components.conditional_avatar: debug
  ```
- You can test a template in **Developer tools → Template** first.

## Image sources

- **Upload** PNG/JPG/GIF/WebP/SVG directly in the dialog (stored in `<config>/.storage/conditional_avatar/` and removed when no longer used)
- `https://…` URL (fetched and cached)
- `/local/avatars/happy.png` → `<config>/www/avatars/happy.png`
- An absolute path inside a folder listed in `allowlist_external_dirs` (`<config>/www` is always allowed)

## Entity attributes

- `active_rule` – name of the matching rule, or `default` (image and text entity)
- `source` – the image currently shown (image entity)

## Dashboard

```yaml
type: picture-entity
entity: image.my_avatar
show_state: false
```

## Requirements

Home Assistant 2025.1.0 or newer.

## License

MIT
