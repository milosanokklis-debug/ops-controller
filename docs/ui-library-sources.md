# Where the UI reference library finds sites

The list sites that were checked for `skills/ui-stages/library`, and which ones may be read. A list site is only used to
find a site: we take its name, link and award, then capture the original public page (`opsctl ui-lib capture`), which
checks that page's own robots rules again.

A site is marked `use` when all three hold:
1. its robots rules allow the list page (`robotsAllow` in `skills/ui-stages/tools/lib/robots.mjs`);
2. its terms, when it has any, do not forbid or limit automated reading or copying of its lists;
3. it says or shows that machines may read it: an open license, an `llms.txt`, a feed, an API, or an AI signal in
   `robots.txt`.

Silence is unclear, and unclear means `no`. Pages are read one at a time per site, at least 3 seconds apart, without an
account. `found_on` in an entry may only name a site marked `use` (`tests/test_ui_library_seed.py`). To add a source, read its
rules and add a row first.

| Site | Good for | Robots | Terms on automated reading | Verdict | Read on |
|---|---|---|---|---|---|
| github.com | open source products with public demos, design systems, component and motion libraries, palettes | allow | [Acceptable use](https://docs.github.com/en/site-policy/acceptable-use-policies/github-acceptable-use-policies) limits scraping of pages to research and archiving, but not its API: lists are read through the API, and carry their own open licenses | use | 2026-12-22 |
| en.wikipedia.org | popular, proven sites; Webby winners | allow | [Terms](https://foundation.wikimedia.org/wiki/Policy:Terms_of_Use): CC BY-SA; automated reading allowed inside the robot policy | use | 2026-12-22 |
| onepagelove.com | landing pages, portfolios, one page sites | allow | [Legal notice](https://onepagelove.com/legal) sets no limit; `robots.txt` says it wants ClaudeBot; `llms.txt`; its API needs an account, so it is not used | use | 2026-12-22 |
| bestwebsite.gallery | award-level sites since 2008, with country, style and color | allow | [Legal notice](https://bestwebsite.gallery/legal-notice) sets no limit; `llms.txt` offers every page as Markdown; feed | use | 2026-12-22 |
| siteofsites.co | current studio, brand and product sites | allow | [Terms](https://www.siteofsites.co/termsandconditions) set no limit; `Content-Signal: ai-input=yes`; `llms.txt` | use | 2026-12-22 |
| navbar.gallery | navigation bars by type | allow | no terms page; `llms.txt` describes the gallery for machines | use | 2026-12-22 |
| footer.design | sites with strong footers | allow | no terms page; `llms.txt` describes the gallery for machines | use | 2026-12-22 |
| nuxt.com | product and company sites (showcase) | allow | no terms page; `Content-Signal: ai-input=yes`, ClaudeBot allowed by name | use | 2026-12-22 |
| framer.com | portfolios, agencies, launches (gallery) | allow | [Terms](https://www.framer.com/legal/terms-of-service/) limit only load on its systems; `Content-Signal: ai-input=yes`; `llms.txt` | use | 2026-12-22 |
| designnominees.com | award nominees from many countries | allow | [Terms](https://www.designnominees.com/terms-condition) set no limit; `llms.txt` | use | 2026-12-22 |
| hoverstat.es | experimental and editorial sites | allow | no terms page; offers a full feed | use | 2026-12-22 |
| ecomm.design | shops | allow | no terms page; offers a feed | use | 2026-12-22 |
| typewolf.com | sites with strong type | allow | no terms page; offers a feed | use | 2026-12-22 |
| awwwards.com | award winners | allow | [Terms](https://www.awwwards.com/terms/): "any unauthorized use or reproduction is strictly prohibited", no commercial use of content | no | 2026-12-22 |
| cssdesignawards.com | award winners | allow | [Terms](https://www.cssdesignawards.com/terms): no copying of any content and data without permission | no | 2026-12-22 |
| thefwa.com | award winners | allow | [Terms](https://thefwa.com/terms) could not be read without scripts, so unclear | no | 2026-12-22 |
| minimal.gallery | minimal sites | allow | [Legal](https://minimal.gallery/legal/) forbids scraping | no | 2026-12-22 |
| saasframe.io | product pages | allow | [Terms](https://www.saasframe.io/terms) forbid automated tools and building a dataset | no | 2026-12-22 |
| curated.design | current sites | allow | [Terms](https://www.curated.design/legal/terms/) forbid scraping the library wholesale; what is less than that is unclear | no | 2026-12-22 |
| a1.gallery | current sites | allow | [Terms](https://www.a1.gallery/terms) forbid keeping its data as a dataset | no | 2026-12-22 |
| mobbin.com | app screens | allow | [Terms](https://mobbin.com/terms) forbid scrapers in one clause and set conditions in another | no | 2026-12-22 |
| rebrand.gallery | brand sites | allow | [Terms](https://rebrand.gallery/terms): the same two clauses | no | 2026-12-22 |
| webdesign-inspiration.com | sites by type and color | allow | [Terms](https://www.webdesign-inspiration.com/terms): strictly personal use, one copy | no | 2026-12-22 |
| madewithvuejs.com | Vue products | allow | [Imprint](https://madewithvuejs.com/imprint): commercial use needs approval | no | 2026-12-22 |
| madewithsvelte.com | Svelte products | allow | [Imprint](https://madewithsvelte.com/imprint): commercial use needs approval | no | 2026-12-22 |
| astro.build | Astro sites (showcase) | allow | [Terms](https://astro.build/terms/) forbid data gathering tools | no | 2026-12-22 |
| colorhunt.co | palettes | allow | [Terms](https://colorhunt.co/terms) do not mention it, and nothing else invites machines | no | 2026-12-22 |
| httpster.net | current sites | no file | no terms page and no feed | no | 2026-12-22 |
| dark.design | dark sites | allow | no terms page and no feed | no | 2026-12-22 |
| darkmodedesign.com | dark sites | allow | no terms page and no feed | no | 2026-12-22 |
| brutalistwebsites.com | brutalist sites | allow | no terms page and no feed | no | 2026-12-22 |
| happyhues.co | palettes | no file | no terms page and no feed | no | 2026-12-22 |
| refero.design | app screens | allow | its page needs scripts and shows no terms link | no | 2026-12-22 |
| godly.website | current sites | refuse | not read | no | 2026-12-22 |
| siteinspire.com | current sites | refuse | not read | no | 2026-12-22 |
| saaslandingpage.com | product pages | refuse | not read | no | 2026-12-22 |
| component.gallery | component examples | refuse | not read | no | 2026-12-22 |
| styles.refero.design | style examples | refuse | not read | no | 2026-12-22 |
| webflow.com | sites made with it | refuse | not read | no | 2026-12-22 |
| nicelydone.club | app screens | refuse | not read | no | 2026-12-22 |
| lapa.ninja | landing pages | allow | refuses our reader (HTTP 403) | no | 2026-12-22 |
| land-book.com | landing pages | allow | refuses our reader (HTTP 403) | no | 2026-12-22 |
| producthunt.com | launches | allow | refuses our reader (HTTP 403) | no | 2026-12-22 |
