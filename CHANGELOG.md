# Changelog

## [0.2.0](https://github.com/smithadifd/investing_companion/compare/v0.1.0...v0.2.0) (2026-12-31)


### Features

* **api:** add a read-only token scope for live data ([#511](https://github.com/smithadifd/investing_companion/issues/511)) ([de0f401](https://github.com/smithadifd/investing_companion/commit/de0f401e0c82ad6a0ecd5ccfac03e7ead5403cff))
* **brand:** use the design sheet's surfaces, mark and focus ring ([#510](https://github.com/smithadifd/investing_companion/issues/510)) ([753fead](https://github.com/smithadifd/investing_companion/commit/753feada3eb95cbc69e2e5fe6708a021b3b918d0))
* **changes:** keep a record of every change to levels, alerts and playbook entries ([#494](https://github.com/smithadifd/investing_companion/issues/494)) ([4135bf1](https://github.com/smithadifd/investing_companion/commit/4135bf11a7e2957ff8c5a715bfe51693bf6bcc30))
* **home:** lead with positions, the market and watchlist highlights ([#477](https://github.com/smithadifd/investing_companion/issues/477)) ([5e870ff](https://github.com/smithadifd/investing_companion/commit/5e870ff084fcee7bd74a35039b0cf45666a58aa6))
* **pack:** context pack 1.8 adds stable ids, alert links, close time and every thesis ([#474](https://github.com/smithadifd/investing_companion/issues/474)) ([1043140](https://github.com/smithadifd/investing_companion/commit/10431401abd8c20d45a9e7d11abb548c0a8cdf92))
* **search:** one search dialog with keyboard support ([#513](https://github.com/smithadifd/investing_companion/issues/513)) ([8ca6912](https://github.com/smithadifd/investing_companion/commit/8ca69124d193f2be7c09ec02c10e9892197bda5a))
* **theme:** make the app dark only ([#507](https://github.com/smithadifd/investing_companion/issues/507)) ([4dc39e6](https://github.com/smithadifd/investing_companion/commit/4dc39e6a20ca2cbf45ae8af65803ac0d59b61f78))
* **watchlist:** show thesis and entry zones on the phone and the equity page ([#473](https://github.com/smithadifd/investing_companion/issues/473)) ([ead1da9](https://github.com/smithadifd/investing_companion/commit/ead1da90a343a09d41e5269de8ba63e7232f6600))


### Bug Fixes

* **alerts:** start fresh when an alert is switched on again or a zone tier changes ([#489](https://github.com/smithadifd/investing_companion/issues/489)) ([6198a78](https://github.com/smithadifd/investing_companion/commit/6198a780edf344250745885bcabf66b326417b91))
* **api:** give one answer to a NUL character in a query ([#509](https://github.com/smithadifd/investing_companion/issues/509)) ([635f5b0](https://github.com/smithadifd/investing_companion/commit/635f5b0e6735e6ea287c1f0ac3062298fb7ffa28))
* **demo:** give the seeded alerts their owner ([#503](https://github.com/smithadifd/investing_companion/issues/503)) ([7571f5a](https://github.com/smithadifd/investing_companion/commit/7571f5a157d69243dbfd157c8a52a0c5e0f57927))
* **demo:** match seeded sales to their buys so Realized P&L is not zero ([#492](https://github.com/smithadifd/investing_companion/issues/492)) ([5f92dd2](https://github.com/smithadifd/investing_companion/commit/5f92dd2659f2e4632df184ce7c38243ed7d0b562))
* **deploy:** allow no localhost web origin by default in the LAN compose file ([#501](https://github.com/smithadifd/investing_companion/issues/501)) ([47bcb4a](https://github.com/smithadifd/investing_companion/commit/47bcb4aa8e89e122fe4411c183beaae56f4a43ed))
* **events:** filter the events list by equity_symbol ([#520](https://github.com/smithadifd/investing_companion/issues/520)) ([03ddec9](https://github.com/smithadifd/investing_companion/commit/03ddec98d5c5f3bea113e6c0373a517690631203))
* **logging:** use one rule for caller input in log lines ([#508](https://github.com/smithadifd/investing_companion/issues/508)) ([961ab72](https://github.com/smithadifd/investing_companion/commit/961ab72e4f1aabb7a01ce81162058c86a9bb3dc7))
* **pack:** leave items with no target and no zones out of watchlist_targets ([#475](https://github.com/smithadifd/investing_companion/issues/475)) ([b460d38](https://github.com/smithadifd/investing_companion/commit/b460d3863272d9735840b0be73d43771e485d62d))
* **pack:** scope recent handoff receipts to the requesting user ([#471](https://github.com/smithadifd/investing_companion/issues/471)) ([9a176ca](https://github.com/smithadifd/investing_companion/commit/9a176ca7b2cb30654c10c2e5131316a9c30d70db))
* probe the production worker every 5 minutes, not every 30 seconds ([#481](https://github.com/smithadifd/investing_companion/issues/481)) ([514cdb7](https://github.com/smithadifd/investing_companion/commit/514cdb787cb508eab783ffda833272eb2d8eca1d))
* scope trade readiness to the reader's playbook and alerts ([#518](https://github.com/smithadifd/investing_companion/issues/518)) ([1325ce5](https://github.com/smithadifd/investing_companion/commit/1325ce532a6cf810e21a66e2b5730ef1a88634d3))
* **scripts:** fail backup and restore closed on dump or SQL errors ([#472](https://github.com/smithadifd/investing_companion/issues/472)) ([09a5e84](https://github.com/smithadifd/investing_companion/commit/09a5e84023a254bb31b4f2ef208c8974e7556223))
* **search:** keep an early Enter until current results arrive ([#519](https://github.com/smithadifd/investing_companion/issues/519)) ([4adbfe4](https://github.com/smithadifd/investing_companion/commit/4adbfe489490af8a9a1091af3cd198e667f729a6))
* **security:** end the false clear-text logging alerts around API tokens ([#497](https://github.com/smithadifd/investing_companion/issues/497)) ([5fcf271](https://github.com/smithadifd/investing_companion/commit/5fcf271ea0e240f856bb45c682b215504f124b7f))
* **security:** keep the query and API tokens out of the access log ([#499](https://github.com/smithadifd/investing_companion/issues/499)) ([16c0c7b](https://github.com/smithadifd/investing_companion/commit/16c0c7b784f49df33cef0e124635308fccca64f6))
* set the HTTP clients' log level to warning ([#506](https://github.com/smithadifd/investing_companion/issues/506)) ([8aaea86](https://github.com/smithadifd/investing_companion/commit/8aaea8690c0ab2279c7bcad0fc02246fc136ebb2))
* **trades:** date performance by the sale and match each sale once ([#495](https://github.com/smithadifd/investing_companion/issues/495)) ([21b3799](https://github.com/smithadifd/investing_companion/commit/21b3799c718708ff950cdec77be669b0259f9d0d))
* **trades:** store a trade and its matches together or not at all ([#496](https://github.com/smithadifd/investing_companion/issues/496)) ([01bed4f](https://github.com/smithadifd/investing_companion/commit/01bed4f79b1d077acfa4776dded88490b02ecd15))
* **triggers:** answer an update with the linked alerts as saved ([#515](https://github.com/smithadifd/investing_companion/issues/515)) ([e94b261](https://github.com/smithadifd/investing_companion/commit/e94b261162d771d1e1b457a5183feb38ec09eceb))
* **watchlist:** an explicit null clears an item's target price, thesis and notes ([#488](https://github.com/smithadifd/investing_companion/issues/488)) ([343b711](https://github.com/smithadifd/investing_companion/commit/343b711818b24105b9aa764114c2529c8863c431))

## 0.1.0 (2026-11-18)

Baseline: first versioned release of Investing Companion. Release notes start after this entry.
