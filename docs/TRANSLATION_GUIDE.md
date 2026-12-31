# Translation guide

The customer site speaks English, Russian and Ukrainian. English is always the source:
people write English, Claude translates it with the shop's glossary, and a person can
correct any translation by hand without it being overwritten later.

| What                                   | Languages        | Where the translations live                        |
| -------------------------------------- | ---------------- | -------------------------------------------------- |
| Interface text (buttons, pages, errors) | en / ru / uk     | `frontend-marketplace/messages/*.json`             |
| Catalogue (products, shelves, holidays) | en / ru / uk     | `<field>_ru` / `<field>_uk` columns in the database |
| Order lines                            | en / ru / uk     | `OrderItem.item_name_ru` / `_uk`, frozen at order time |
| Server messages and customer emails    | en / ru / uk     | `backend/locale/{ru,uk}/LC_MESSAGES/django.po`     |
| Admin panel, festival till, Slack, PDF invoices | English only | -                                            |
| Reviews                                | as written       | -                                                  |
| Customer data (names, email, phone, addresses, notes) | never translated | typed in Latin letters in every language |

## Addresses and language choice

- Every storefront page has a language prefix: `/en/...`, `/ru/...`, `/ua/...` (the
  Ukrainian locale code is `uk`, its prefix `/ua`).
- An address without a prefix redirects: to the language picked before (the `NEXT_LOCALE`
  cookie, kept for a year), otherwise to the browser's language (Russian -> `/ru`,
  Ukrainian -> `/ua`, anything else -> `/en`). Rules: `src/i18n/routing.ts`, `src/middleware.ts`.
- Staff pages (`src/app/(staff)`: admin panel, festival) have no prefix and stay English.
- An address under a language that is not a page (`/ru/nope/`, `/ua/shop/extra/`) shows the
  "page not found" page in that language, inside the shop's header and footer, with a real
  404 status. The middleware decides this from `STOREFRONT_ROUTES` in
  `frontend-marketplace/src/i18n/storefrontRoutes.ts`: **add every new storefront page
  there** (`storefrontRoutes.test.ts` fails until you do, otherwise the page would answer
  404). A missing product answers 404 from its own page. `/uk/...` (the language code
  people may type) redirects to `/ua/...`.
- Indexable pages publish `hreflang` alternates and a canonical address per language
  (`localizedAlternates` in `src/i18n/metadata.ts`). Private pages set only a title.

## Interface text (frontend)

### Writing code

- Text comes from `messages/en.json` through next-intl:
  `useTranslations("cart")` in client components, `await getTranslations("cart")` in
  server components (call `setRequestLocale(locale)` first in pages and layouts).
- Links and navigation use `@/i18n/navigation` (`Link`, `useRouter`, `usePathname`,
  `redirect`), which add the language prefix. `usePathname()` returns the address
  without it, so path comparisons stay simple. Staff code keeps `next/link`.
- Quantities use ICU plurals with `#`: `"{count, plural, one {# item} other {# items}}"`.
  Never build plurals in code: Russian and Ukrainian have four forms.
- Formatting in markup uses tags: `t.rich("title", { accent: (c) => <span>{c}</span> })`
  with `"About <accent>Landar's Food</accent>"`. Never split a sentence into several keys.
- Prices are formatted before they go in (`formatGbpPrice` -> `£12.50`); dates and
  numbers use `Intl` with `useLocaleTag()` / `useFormatter()`.
- Plain modules (`src/lib`, `src/utils`) return codes or take a translator argument;
  they do not import next-intl. Server error messages are shown through
  `useApiErrorMessage()`: text the backend already translated is shown as is, the
  client's own failures (timeout, network, rate limit) come from `apiErrors.*`.
- Tab titles are only the page's own title: the layout appends `| Landar's Food`.

### Adding or changing a text

1. Edit `messages/en.json` only.
2. If the text needs context a translator would ask for (a field that must be typed in
   Latin letters, a line break that matters, a unit), add a note to
   `messages/translator-notes.json` (`notes` for a key or a whole namespace,
   `keepEnglish` for keys copied as they are).
3. Translate and commit `en.json`, `ru.json`, `uk.json` and `translation-state.json`
   together:

   ```bash
   cd backend
   python manage.py translate_messages --dry-run   # what would be sent
   python manage.py translate_messages
   ```

   In Docker, mount the catalogue:
   `docker run --rm -e ANTHROPIC_API_KEY -v "$PWD/backend:/backend" -v "$PWD/frontend-marketplace/messages:/messages" -w /backend <backend image> python manage.py translate_messages --messages-dir /messages`

Until a text is translated the page shows the English one (`mergeWithFallback`), never a
raw key.

### Correcting a translation by hand

Edit `ru.json` / `uk.json` directly. The next run notices the change and keeps it; if
the English later changes, the run reports it ("hand correction kept, but its English
changed") instead of overwriting it. `--include-manual` replaces such outdated
corrections with a fresh translation.

### Checks

- `src/i18n/__tests__/messages.test.ts` (Jest): every message is valid ICU; translations
  keep the English arguments and tags; Russian and Ukrainian plurals have
  one / few / many / other; no stray keys; once a language is generated, no key is missing.
- `python manage.py translate_messages --check`: fails when anything is untranslated,
  outdated or obsolete. Needs no API key, suitable for CI.
- Component tests render with the real English catalogue (`jest.setup.js`); a missing
  key fails the test.

## Catalogue content (backend)

- Translatable fields are listed in `backend/localization/registry.py`; each has
  `_ru` / `_uk` columns. The API returns the language the request asks for
  (`?lang=` on catalogue requests, the `X-Site-Language` header elsewhere) and falls
  back to English per field. Cache keys include the language.
- Saving English text queues a translation (Celery); a sweep every 30 minutes catches up.
- When the English changes, its machine translations are blanked in the same step (the
  sweep does it for bulk updates), with or without an API key: customers read the current
  English until the new translation lands, never an old ingredient or allergen list.
  Hand-edited text stays; check it yourself when the admin says its English changed.
  First fill or after a bulk import: `python manage.py translate_content`.
- Django admin shows a collapsed "Translations" block per model. A field edited there is
  marked manual and never overwritten automatically; the admin shows when its English has
  changed since. The "Retranslate selected" action redoes machine translations and keeps
  hand edits.
- Order lines keep the product name in all three languages as it was when the order was
  placed. Orders placed before this existed: `python manage.py backfill_order_item_names`.

## Server messages and emails (backend)

- Customer-facing server messages and the email templates use Django's gettext. The
  language comes from the request (`X-Site-Language`); emails sent in the background use
  the language saved with the verification or reset link that triggered them, otherwise
  the customer's `preferred_language` (kept equal to the language they last browsed in while signed in).
- After changing such texts:

  ```bash
  python manage.py makemessages -l ru -l uk --no-obsolete --ignore=admin.py --ignore='templates/admin/*' --ignore='static/*' --ignore='media/*' --ignore='db/*'
  python manage.py translate_po
  ```

  `translate_po` fills empty and fuzzy entries, keeps entries corrected by hand, and
  compiles the `.mo` files (committed).
- Messages from the Contact page (`backend/contact`) reach the team in English (support
  inbox and Telegram); what the customer wrote is kept exactly as written, in any language.
  Only the form's own error messages follow the site language.

## The translator

- `backend/localization/translator.py`: Claude with a JSON-schema answer, streaming, and
  server-side fallbacks if the model declines a batch. Settings: `TRANSLATION_MODEL`,
  `TRANSLATION_EFFORT`; it is on when `ANTHROPIC_API_KEY` is set (or `TRANSLATION_ENABLED=true`).
- `backend/localization/glossary.json`: shop-wide style (lowercase «вы» / «ви», «ё» in
  Russian, «ёлочки» quotes) and the mandatory dish names. Edit it, then retranslate with
  `--force` where the change matters.
- `backend/localization/validation.py`: every answer is checked (placeholders, ICU
  plurals, tags, line breaks, Cyrillic present, no letters of the other language) and
  sent back with the reasons if it fails. A string that keeps failing is not saved:
  customers see English rather than a broken translation.
