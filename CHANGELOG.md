# Changelog

## [0.2.0](https://github.com/sabadia/scenshop/compare/scenshop-v0.1.0...scenshop-v0.2.0) (2026-12-11)


### Features

* **api:** add CPU Docker image and Dart client CI check ([#77](https://github.com/sabadia/scenshop/issues/77)) ([9321c14](https://github.com/sabadia/scenshop/commit/9321c1421851d25265858e216a72a318c7471358681cb46794673f0466cfe65a))
* **api:** add REST API v1 with media upload, jobs lifecycle, SSE events and serve command ([#75](https://github.com/sabadia/scenshop/issues/75)) ([cfba5f9](https://github.com/sabadia/scenshop/commit/cfba5f9cf639e758e4f9dac7170b9102f85f7205baeead7b140f6cd5831cb837))

## 0.1.0 (2026-12-11)


### Features

* **cli:** verify real dub --subs end to end, fix worker queue cleanup and unknown-cost reporting ([#67](https://github.com/sabadia/scenshop/issues/67)) ([199a6a6](https://github.com/sabadia/scenshop/commit/199a6a6be977fdc3adab081dbb9e8ca096a4a55badce6bd5a558584d6fb70613)), closes [#62](https://github.com/sabadia/scenshop/issues/62)
* **config:** add unified settings and content-safe logging setup ([#41](https://github.com/sabadia/scenshop/issues/41)) ([fe65c0b](https://github.com/sabadia/scenshop/commit/fe65c0b975478ac53f9eb331e15f49210f2dd7223086b9da3d7cb1f062934fc6))
* **domain:** add core models, provider catalog and progress event contract ([#40](https://github.com/sabadia/scenshop/issues/40)) ([2746696](https://github.com/sabadia/scenshop/commit/2746696a655b6438618c34182473d4d660256d1b4346dc6002fad09af7a028c4))
* **engine:** add pipeline engine with stages, checkpointing and fake providers ([#45](https://github.com/sabadia/scenshop/issues/45)) ([0e06601](https://github.com/sabadia/scenshop/commit/0e06601fd6f9e7fa2eb9dd1f84d5389fdaf4a2d61495f0fe5010dc3f0746b650))
* **hardware:** add runtime hardware probe and ffmpeg media toolkit ([#42](https://github.com/sabadia/scenshop/issues/42)) ([6e636bd](https://github.com/sabadia/scenshop/commit/6e636bdcacbc4cff3ca274158b530b48a91a98b14fbff731e1c5899e04931eb3))
* **jobs:** add SQLite job store, JobManager with spawned workers, and dub/jobs CLI ([#47](https://github.com/sabadia/scenshop/issues/47)) ([4b4020a](https://github.com/sabadia/scenshop/commit/4b4020af906422dc540f703b5026f5251cc36c045fe3b788aba693034119d795))
* **safety:** add content-aware provider selection, doctor and inspect commands ([#43](https://github.com/sabadia/scenshop/issues/43)) ([7b8285c](https://github.com/sabadia/scenshop/commit/7b8285cd1c3bc337de9c97e97a77df15498109ca0421d9476a7a792df2a27f62))
* **stt:** add language detection on speech windows, hallucination filters and STT adapters ([#55](https://github.com/sabadia/scenshop/issues/55)) ([260a807](https://github.com/sabadia/scenshop/commit/260a80744d79e38d160d9a1b76c9430cf885e4608735b7eab0410a9a26d6845d))
* **translate:** add MADLAD-400 fallback, configurable OpenAI base URL and vendor policy ADR ([#66](https://github.com/sabadia/scenshop/issues/66)) ([0105111](https://github.com/sabadia/scenshop/commit/01051119501348111df1380cfddc939c9972bb6f03ee9184f7316ac1d4518327))
* **translate:** add Pydantic AI and OpenAI-compatible translators with refusal fallback chain and cost ledger ([#64](https://github.com/sabadia/scenshop/issues/64)) ([ca980bd](https://github.com/sabadia/scenshop/commit/ca980bd4bd79068d8c652e25b4111d651d546b73028e5932b4f03df49f069f14))


### Documentation

* add ADRs 0001-0006 for architecture, licensing, jobs, sync, privacy and content policy ([#39](https://github.com/sabadia/scenshop/issues/39)) ([0257c00](https://github.com/sabadia/scenshop/commit/0257c0015edeff3f9bb7c69c3040e983310dd41625d6b149ea2c67e8148ad21d)), closes [#19](https://github.com/sabadia/scenshop/issues/19)
