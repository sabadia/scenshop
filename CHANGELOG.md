# Changelog

## [1.0.2](https://github.com/sabadia/scenshop/compare/scenshop-v1.0.1...scenshop-v1.0.2) (2026-12-11)


### Documentation

* correct the CUDA provider note in the Docker guide ([#148](https://github.com/sabadia/scenshop/issues/148)) ([106bcf4](https://github.com/sabadia/scenshop/commit/106bcf43ec1ca1957537947941737499be930a7cf391c1033b30103b9c013afa))
* master README and a complete documentation set ([#145](https://github.com/sabadia/scenshop/issues/145)) ([b07f6c0](https://github.com/sabadia/scenshop/commit/b07f6c0bf2f17b4223fc05dde294200ca6c942ef19992063b4c3cf7a3deb61fe))

## [1.0.1](https://github.com/sabadia/scenshop/compare/scenshop-v1.0.0...scenshop-v1.0.1) (2026-12-11)


### Bug Fixes

* **api:** list the stock voices of the usable speech providers ([#141](https://github.com/sabadia/scenshop/issues/141)) ([fb38f8a](https://github.com/sabadia/scenshop/commit/fb38f8a890b79cbb4af4bfde34d1affdb2baf7a8e2e3211a394b9fdb2d1cc60b)), closes [#140](https://github.com/sabadia/scenshop/issues/140)
* **ci:** publish to PyPI without PEP 740 attestations when called from release-please ([#136](https://github.com/sabadia/scenshop/issues/136)) ([c59cc58](https://github.com/sabadia/scenshop/commit/c59cc5885d5bcf14ff5b869d2c6e208a49916c7130d73a13d61122628956e31e)), closes [#135](https://github.com/sabadia/scenshop/issues/135)
* **docker:** run ONNX models on the GPU in the CUDA image ([#139](https://github.com/sabadia/scenshop/issues/139)) ([90dc007](https://github.com/sabadia/scenshop/commit/90dc00761f58bb61e881d9c257a6643fa4978b98a1b2e2752c890601df084ca8)), closes [#138](https://github.com/sabadia/scenshop/issues/138)

## [1.0.0](https://github.com/sabadia/scenshop/compare/scenshop-v0.6.0...scenshop-v1.0.0) (2026-12-11)


### Features

* **observability:** job and stage spans, sanitized error tracking and metrics ([#129](https://github.com/sabadia/scenshop/issues/129)) ([8b141cd](https://github.com/sabadia/scenshop/commit/8b141cdd0f24e6af8f96f2f176c19d217d910384414638d38ee0fa50ef5f04f1))

## [0.6.0](https://github.com/sabadia/scenshop/compare/scenshop-v0.5.0...scenshop-v0.6.0) (2026-12-11)


### Features

* **retention:** apply retention.days and add scenshop jobs purge ([#121](https://github.com/sabadia/scenshop/issues/121)) ([e62fb18](https://github.com/sabadia/scenshop/commit/e62fb18e3d7a4b4a9839138e27880e9057fd435232260cc79b440630208acab9)), closes [#115](https://github.com/sabadia/scenshop/issues/115)


### Documentation

* documentation site and API stability policy ([#126](https://github.com/sabadia/scenshop/issues/126)) ([551111f](https://github.com/sabadia/scenshop/commit/551111f8a0154ba7877f8e206721f7f904e1c7f07fff17f934f122de2989a610)), closes [#119](https://github.com/sabadia/scenshop/issues/119)

## [0.5.0](https://github.com/sabadia/scenshop/compare/scenshop-v0.4.0...scenshop-v0.5.0) (2026-12-11)


### Features

* **clone:** opt-in voice cloning with consent gate, ElevenLabs cloning and audit log ([#112](https://github.com/sabadia/scenshop/issues/112)) ([ce7786d](https://github.com/sabadia/scenshop/commit/ce7786d9f4ad755dcb1aee3d9b3511e0afeb7857398fdee5df77d4721821d1a0)), closes [#108](https://github.com/sabadia/scenshop/issues/108)
* **clone:** select and cut a clean reference clip per speaker ([#110](https://github.com/sabadia/scenshop/issues/110)) ([714eee1](https://github.com/sabadia/scenshop/commit/714eee10f64278663712f791e2a8f54c67e8e1f796e6d39d0231ed403b93c431)), closes [#107](https://github.com/sabadia/scenshop/issues/107)
* **edit:** edit translated lines and re-render without redoing earlier stages ([#113](https://github.com/sabadia/scenshop/issues/113)) ([21d4914](https://github.com/sabadia/scenshop/commit/21d4914b109c4fca72c63f19fb496b849f7680e4c5ba98b3679816c07b373177)), closes [#109](https://github.com/sabadia/scenshop/issues/109)

## [0.4.0](https://github.com/sabadia/scenshop/compare/scenshop-v0.3.0...scenshop-v0.4.0) (2026-12-11)


### Features

* **cli:** add --no-separation and --no-diarization, record CI benchmark and re-validated defaults ([#106](https://github.com/sabadia/scenshop/issues/106)) ([52145cd](https://github.com/sabadia/scenshop/commit/52145cd4549fc5323a46492db1ed2931869ff01235478f50f2cb868a18b3004d))
* **cost:** preflight cost estimate and max-cost enforcement for STT, translation and TTS ([#99](https://github.com/sabadia/scenshop/issues/99)) ([b12e229](https://github.com/sabadia/scenshop/commit/b12e2297596548af75bc90fa874793d64c9703fbaba14cf4417abe201b17e018)), closes [#94](https://github.com/sabadia/scenshop/issues/94)
* **docker:** add CUDA image and a GHCR publishing workflow ([#105](https://github.com/sabadia/scenshop/issues/105)) ([f5feb05](https://github.com/sabadia/scenshop/commit/f5feb05c550c44a931b76cfe33095df61c3e22ecd70240f26d24f97f828da7c9))
* **eval:** add benchmark harness, quality metrics and nightly workflow ([#103](https://github.com/sabadia/scenshop/issues/103)) ([d3de78a](https://github.com/sabadia/scenshop/commit/d3de78a7d3bb66b021c37ea93b0d32e1682d63a816e136123f661ac6614eb90d)), closes [#96](https://github.com/sabadia/scenshop/issues/96)
* **models:** add model manager CLI to list, pull and remove local models ([#101](https://github.com/sabadia/scenshop/issues/101)) ([9b468ba](https://github.com/sabadia/scenshop/commit/9b468bad57a3f08a89e97a3de8e899a93f3de84539f13671b719a46d52162267)), closes [#95](https://github.com/sabadia/scenshop/issues/95)


### Bug Fixes

* **models:** free the real Whisper weights when removing a model ([#102](https://github.com/sabadia/scenshop/issues/102)) ([8a1b8d2](https://github.com/sabadia/scenshop/commit/8a1b8d299ad56bfcf151ad39d4e34d48f36150cec06f8588bc9dca618d734288)), closes [#95](https://github.com/sabadia/scenshop/issues/95)


### Documentation

* **adr:** record Parakeet, whisper.cpp and rating-classifier spike outcomes ([#104](https://github.com/sabadia/scenshop/issues/104)) ([b8d569b](https://github.com/sabadia/scenshop/commit/b8d569baa1f67e0f2927f7e650d60d8320eadf1c5fe3bd9f4e33a8dd85733c64)), closes [#97](https://github.com/sabadia/scenshop/issues/97)

## [0.3.0](https://github.com/sabadia/scenshop/compare/scenshop-v0.2.0...scenshop-v0.3.0) (2026-12-11)


### Features

* **diarization:** add pyannote speaker labels with speaker-pure segments ([#91](https://github.com/sabadia/scenshop/issues/91)) ([e8581a6](https://github.com/sabadia/scenshop/commit/e8581a6cfd268a5b3d9b891d814845edb66cf5df32a3485376ae26c27d5b47ac)), closes [#84](https://github.com/sabadia/scenshop/issues/84)
* **dub:** verify real dub end to end and stop fitted clips overlapping the next line ([#92](https://github.com/sabadia/scenshop/issues/92)) ([662000c](https://github.com/sabadia/scenshop/commit/662000ce85b305793c6debb3013bbe65fd4169df03333102aba7478507fbdd25)), closes [#85](https://github.com/sabadia/scenshop/issues/85)
* **media:** real ffmpeg dub mix, encode and time stretchers ([#87](https://github.com/sabadia/scenshop/issues/87)) ([23aeb6b](https://github.com/sabadia/scenshop/commit/23aeb6bccea84fa7810d5ddb30ba497c9a6a42b8d0cf5998b549bc151ee13185))
* **separation:** add audio-separator vocal and background split ([#90](https://github.com/sabadia/scenshop/issues/90)) ([22e9fda](https://github.com/sabadia/scenshop/commit/22e9fdaf146fffdfcc9f8d7c1cd2cb34b5fc76b1ea5193a90edf47b6d5b130f2)), closes [#83](https://github.com/sabadia/scenshop/issues/83)
* **tts:** add Kokoro local and ElevenLabs cloud synthesizers ([#89](https://github.com/sabadia/scenshop/issues/89)) ([ff2675d](https://github.com/sabadia/scenshop/commit/ff2675d01bc957b24d01d1e951ebbc0f9b542e24a53efe039c6faa483080e013))


### Documentation

* document dubbed audio, voices, separation and speaker extras ([#93](https://github.com/sabadia/scenshop/issues/93)) ([d5ddb34](https://github.com/sabadia/scenshop/commit/d5ddb34a2f3a19c5ad48e6d4648cfc24640d586d47ed89e39b466594e4babf4a))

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
