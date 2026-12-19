# Conditional Avatar

[![hacs_badge](https://img.shields.io/badge/HACS-Custom-orange.svg)](https://github.com/hacs/integration)

A Home Assistant helper that creates **image entities whose picture changes based on conditions** — e.g. a portrait that shows *home / away / asleep*, a house picture for day and night, or a washing-machine icon that switches while it's running.

Each avatar is an `image.*` entity, so it works in the Picture Entity card, Picture Glance, notifications and more.

## Installation via HACS

1. In HACS, open the three-dot menu → **Custom repositories**.
2. Add `https://github.com/Khodrin/conditional_avatar` with category **Integration**.
3. Search for **Conditional Avatar**, download it and **restart Home Assistant**.
4. **Settings → Devices & services → Add integration → Conditional Avatar**. Each avatar appears on the Integrations page as an entry with one device and one `image` entity.

### Manual installation
Copy `custom_components/conditional_avatar` into `<config>/custom_components/` and restart.

## Usage

Create an avatar with a name and a default image, then click **Configure** on it to manage rules:

- **Add a rule** – conditions plus an image. The condition editor is the same one used in the automation editor (State, Numeric state, Time, Sun, Zone, Template, And/Or/Not …); all conditions in a rule must pass.
- **Edit, reorder or delete** – pick a rule, then Edit / Move up / Move down / Delete.
- **Change default image**
- **Save and apply** – nothing changes until you save.

Rules are evaluated top to bottom; **the first rule whose conditions pass wins**, otherwise the default image is shown. The picture updates instantly when an entity or template used in a condition changes; time/sun conditions are re-checked every minute.

## Image sources

- **Upload** PNG/JPG/GIF/WebP/SVG directly in the dialog (stored in `<config>/.storage/conditional_avatar/` and removed when no longer used)
- `https://…` URL (fetched and cached)
- `/local/avatars/happy.png` → `<config>/www/avatars/happy.png`
- An absolute path inside a folder listed in `allowlist_external_dirs` (`<config>/www` is always allowed)

## Entity attributes

- `active_rule` – name of the matching rule, or `default`
- `source` – the image currently shown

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
