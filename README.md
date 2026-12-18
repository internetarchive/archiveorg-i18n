# archiveorg-i18n

Translations for archive.org. Translators edit the strings in Weblate at [translate.archive.org](https://translate.archive.org/projects/archiveorg/), not by pull request here.

## Layout

One folder per project, one file per language:

```
offshoot/es.xlf
elements/es.xlf
collection-browser/es.xlf
```

Files are XLIFF 1.2 in Weblate's formatting. Each project is its own Weblate component: `offshoot`, `elements` and `collection-browser` so far, petabox later.

## How it works

1. Offshoot, elements and collection-browser extract their source strings on every merge to their main branch and commit the updated `.xlf` files here.
2. Weblate picks up the change (through the repo's push webhook) and translators work on it there.
3. Weblate pushes the translations to the `weblate` branch and opens a pull request. Nothing from Weblate goes straight to `main`. The `Validate translations` check runs on that PR and fails it if a file doesn't parse or a translation changes the source's placeholders or markup.
4. Offshoot's build pulls `main`, checks each language file (it has to parse and its placeholders have to match the source), and only uses the ones that pass. A failing language keeps the copy offshoot already has. Elements and collection-browser do the same check when their `i18n-pull` workflow runs before a release.

For the full flow, and what a developer does when adding or changing UI text, see the [localization guide](https://git.archive.org/www/offshoot/-/blob/main/support/localization/README.md) in offshoot (IA staff only).

## Adding a language

Adding a language in Weblate is turned off, since there's no base file. To add one, add it to `targetLocales` in the project and commit its `.xlf` here.

## Reviewers

Per-language reviewers: TBD (WEBDEV-10125).

## License

AGPL-3.0, same as offshoot. See LICENSE.
