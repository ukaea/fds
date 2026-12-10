# Changelog

## [0.4.1](https://github.com/ukaea/fds/compare/v0.4.0...v0.4.1) (2026-12-10)


### Bug Fixes

* Enforce the UI's Content-Security-Policy ([#377](https://github.com/ukaea/fds/issues/377)) ([f95a69b](https://github.com/ukaea/fds/commit/f95a69b3b3695e62fc8517bcdfa8cbec97b5dbcb))

## [0.4.0](https://github.com/ukaea/fds/compare/v0.3.1...v0.4.0) (2026-12-07)


### ⚠ BREAKING CHANGES

* Every path, field, query parameter and JSON-LD key that named a device or shot now names a facility or experiment, and the old names are not kept. Clients must use the new names, and identifiers under /v1/devices/ no longer resolve.
* The reference UI refuses every write unless AUTH_URL is set to the address people use.
* People signed in without a role no longer see restricted Devices and Shots that list no read_roles. To keep them visible, set read_roles on the Device, or [] for anyone signed in.

### Features

* Rename Device to Facility and Shot to Experiment ([#368](https://github.com/ukaea/fds/issues/368)) ([6e24195](https://github.com/ukaea/fds/commit/6e24195a0009e2a935de871062a628e11c1f2aa4))


### Bug Fixes

* Close gaps in access checks and test every route and MCP function ([#365](https://github.com/ukaea/fds/issues/365)) ([0dbdb70](https://github.com/ukaea/fds/commit/0dbdb70d2479cc9b673adf483f87edaf52f373d5))
* Secure the UI's session, caching and headers ([#369](https://github.com/ukaea/fds/issues/369)) ([04a40c6](https://github.com/ukaea/fds/commit/04a40c6bfefaf171533f9ef067799c5e69086f48))


### Documentation

* Show httpx2 in the Python examples ([#362](https://github.com/ukaea/fds/issues/362)) ([9708395](https://github.com/ukaea/fds/commit/97083955aa7257b9efaf8fecf9408dd971653feb))

## [0.3.1](https://github.com/ukaea/fds/compare/v0.3.0...v0.3.1) (2026-11-27)


### Features

* Show the signed-in username and roles in the user menu ([#336](https://github.com/ukaea/fds/issues/336)) ([2c3008e](https://github.com/ukaea/fds/commit/2c3008ec7956d914543b8815df52f5c3e94dad72))


### Bug Fixes

* End the login service's session when signing out ([#334](https://github.com/ukaea/fds/issues/334)) ([e5bb71a](https://github.com/ukaea/fds/commit/e5bb71a1d533d58928011202319a75aa84d920db))

## [0.3.0](https://github.com/ukaea/fds/compare/v0.2.0...v0.3.0) (2026-11-27)


### ⚠ BREAKING CHANGES

* The <device>_admin and shot-operator:<device> roles no longer grant anything, and required_scopes and allowed_scopes are renamed read_roles and allowed_roles. After upgrading, set each Device's read_roles and write_roles; until then only fds-admin writes, or reads restricted records. A required_scopes list naming several roles now lets in anyone holding one of them.

### Features

* Let records name the roles that read and write them ([#331](https://github.com/ukaea/fds/issues/331)) ([8fdb03e](https://github.com/ukaea/fds/commit/8fdb03ec1e24705073ea69efe99b3bccd619d903))


### Bug Fixes

* Check a writer's issuer against the record's allowed_idps ([GHSA-872j-2j88-hgh3](https://github.com/ukaea/fds/security/advisories/GHSA-872j-2j88-hgh3)) ([33d6d7b](https://github.com/ukaea/fds/commit/33d6d7b9f8ada5e9c5f9c0955b850b673c906032))
* Wrap long titles on dataset cards ([#325](https://github.com/ukaea/fds/issues/325)) ([efe8f00](https://github.com/ukaea/fds/commit/efe8f0044c131d5f271356418e0b3fd56afe2aa6))

## [0.2.0](https://github.com/ukaea/fds/compare/v0.1.1...v0.2.0) (2026-11-25)


### ⚠ BREAKING CHANGES

* A request that needs a token and has none now gets 401 instead of 403. A signed-in caller without the role still gets 403. Clients that took 403 to mean "sign in" should treat 401 that way.

### Features

* Create a Collection with its member Datasets in one request ([#311](https://github.com/ukaea/fds/issues/311)) ([d19b125](https://github.com/ukaea/fds/commit/d19b125b9f80ec350fd2945195c07ea960415ec8))
* Create an Activity's output Datasets in the same request ([#306](https://github.com/ukaea/fds/issues/306)) ([7059c39](https://github.com/ukaea/fds/commit/7059c3969c8fce76b76adb7d757a2a1102d2a1fa))
* Group repeated annotations and list properties first ([#299](https://github.com/ukaea/fds/issues/299)) ([b33666e](https://github.com/ukaea/fds/commit/b33666e2c4b7b9026d29dfdeccb87385be97b472))
* Publish protected resource metadata so clients can find where to log in ([#324](https://github.com/ukaea/fds/issues/324)) ([f01c872](https://github.com/ukaea/fds/commit/f01c872bcfe8b4fb9f09008c0057f62036392a86))
* Record each request's duration and database time in its log line ([#303](https://github.com/ukaea/fds/issues/303)) ([62566bc](https://github.com/ukaea/fds/commit/62566bc21ae04f987210500432dc918f8a6b2e0d))
* Serve an MCP server at /mcp for LLM clients ([#318](https://github.com/ukaea/fds/issues/318)) ([cb9a2e5](https://github.com/ukaea/fds/commit/cb9a2e543b9e506522e65065fe2874b79773eca4)), closes [#227](https://github.com/ukaea/fds/issues/227)
* Show a shot's Collections as tabs ([#314](https://github.com/ukaea/fds/issues/314)) ([dee4f3b](https://github.com/ukaea/fds/commit/dee4f3b100b61554ebe88d0908e153b1ea7efae7))
* Show each member's shot and version on a Collection page ([#312](https://github.com/ukaea/fds/issues/312)) ([16756d2](https://github.com/ukaea/fds/commit/16756d28b6f43c9804af7fd0924db6bb01c4104c))


### Bug Fixes

* Show provenance graph details in a side panel ([#294](https://github.com/ukaea/fds/issues/294)) ([5ae6f55](https://github.com/ukaea/fds/commit/5ae6f55bd50db36af7690ebdd5388e4d8e0fb37e))

## [0.1.1](https://github.com/ukaea/fds/compare/v0.1.0...v0.1.1) (2026-11-09)


### Performance Improvements

* Read property searches from tables the database keeps ([#279](https://github.com/ukaea/fds/issues/279)) ([db0ac3e](https://github.com/ukaea/fds/commit/db0ac3e5df0ae030df6df61a6a37141155ef5c00))
* Store JSON as jsonb and halve property summary times ([#277](https://github.com/ukaea/fds/issues/277)) ([fcd1725](https://github.com/ukaea/fds/commit/fcd1725e40e1d5386f15e7e6f07384f66ccbc7ad))

## [0.1.0](https://github.com/ukaea/fds/compare/v0.0.9...v0.1.0) (2026-11-09)


### ⚠ BREAKING CHANGES

* Address records by id and find them by name through listings ([#272](https://github.com/ukaea/fds/issues/272))
* a scientific metadata value must be text, a number, a boolean or null; an object or a list is rejected. Write an object as a group of properties, and several values as several properties with the same name. A property name can no longer contain `.` or `:`.

### Features

* Answer dataset listings in JSON-LD when asked ([#220](https://github.com/ukaea/fds/issues/220)) ([e75a668](https://github.com/ukaea/fds/commit/e75a668cd557902ee6f078bbaa426e1788678448))
* Find simulation runs by shot ([#215](https://github.com/ukaea/fds/issues/215)) ([4307d70](https://github.com/ukaea/fds/commit/4307d700c5f6b945b68a6ac1e83190ffd1d8b0df))
* Keep a renamed record's old and new name in the audit trail ([#262](https://github.com/ukaea/fds/issues/262)) ([23fb0e8](https://github.com/ukaea/fds/commit/23fb0e8fe9ccb21b0773d6216610b8b5550bc44b))
* Let a collection replace an earlier pass ([#254](https://github.com/ukaea/fds/issues/254)) ([ff94c8a](https://github.com/ukaea/fds/commit/ff94c8ab86dc0754d68bf57690f2078f899fd5b6))
* Let a dataset replace earlier versions, and name a point in a store's history ([#253](https://github.com/ukaea/fds/issues/253)) ([d6c9cd9](https://github.com/ukaea/fds/commit/d6c9cd9a4f1a42eeaeed4a5ceed9f9468e47ffb4))
* Let scientific metadata properties nest in groups ([#263](https://github.com/ukaea/fds/issues/263)) ([384283c](https://github.com/ukaea/fds/commit/384283cda5c0759b6ba1633f3b3573e1630fd7c2))
* Match a group's filters within one entry of it ([#266](https://github.com/ukaea/fds/issues/266)) ([331dc80](https://github.com/ukaea/fds/commit/331dc801a20de5ea953c096a2a6e8eb76ac43312))
* Name a dataset's device and shot in its JSON-LD ([#219](https://github.com/ukaea/fds/issues/219)) ([ce00e07](https://github.com/ukaea/fds/commit/ce00e07f1c4386d1b6782424c926bca525242418))
* Publish grouped scientific metadata as nested PropertyValues ([#264](https://github.com/ukaea/fds/issues/264)) ([662cf32](https://github.com/ukaea/fds/commit/662cf32d684a30321e039bf28be7168e9885d88e))
* Say when each run started, and keep run badges inside their cards ([#214](https://github.com/ukaea/fds/issues/214)) ([43e76f5](https://github.com/ukaea/fds/commit/43e76f5d0b55320efc19d0bb2efdf4fa0f0d6378))
* Search other FDS catalogues alongside this one ([#257](https://github.com/ukaea/fds/issues/257)) ([ef71304](https://github.com/ukaea/fds/commit/ef71304b76a704cfbfdf59c0d37c36146360aa9c))
* Show how many shots each filter value describes ([#207](https://github.com/ukaea/fds/issues/207)) ([6305f0a](https://github.com/ukaea/fds/commit/6305f0a0ad845f594858064de58ed29608be3dfe))
* Show metadata groups in the UI and disable filter options that cannot match ([#267](https://github.com/ukaea/fds/issues/267)) ([de9f670](https://github.com/ukaea/fds/commit/de9f670504b36419484a138d90329c161c901ae3))
* Show other catalogues' datasets on the Simulations and shot pages ([#259](https://github.com/ukaea/fds/issues/259)) ([fe18cb4](https://github.com/ukaea/fds/commit/fe18cb4cbec9188102dbe84c9e2bb7c7f74b556f))


### Bug Fixes

* Accept minted tokens when FDS runs from a checkout ([#234](https://github.com/ukaea/fds/issues/234)) ([132fcac](https://github.com/ukaea/fds/commit/132fcac7b1b5970bb061a5739a6b43565ee69fb1))
* Address records by id and find them by name through listings ([#272](https://github.com/ukaea/fds/issues/272)) ([aa5e2ca](https://github.com/ukaea/fds/commit/aa5e2ca14ab86dae5ed114289923b172582b8b26))
* Choose JSON or JSON-LD by the Accept header's preferences ([#255](https://github.com/ukaea/fds/issues/255)) ([05ba8d5](https://github.com/ukaea/fds/commit/05ba8d52a3301a779fe32ee6d31ac69a2f0630d1))
* Give each key mint-token.py makes an ID of its own ([#243](https://github.com/ukaea/fds/issues/243)) ([e8f68ab](https://github.com/ukaea/fds/commit/e8f68abba354ee2a7df33fe6b5af4e3af009c15a))
* Keep a run's parameters whole when its JSON-LD is read as linked data ([#216](https://github.com/ukaea/fds/issues/216)) ([9863223](https://github.com/ukaea/fds/commit/986322314721420f5085bfb8635a4875ee1678ed))
* Keep the shot range filter responsive ([#274](https://github.com/ukaea/fds/issues/274)) ([4bb97a3](https://github.com/ukaea/fds/commit/4bb97a3a8d2ae8b1df5a9a40523bdfc7d8a228fd))
* Name the catalogue without the API version ([#258](https://github.com/ukaea/fds/issues/258)) ([144c9c7](https://github.com/ukaea/fds/commit/144c9c749af6c20ff28dd7c6121b6b5659b61a84))
* Refuse a null device or shot when updating a dataset or collection ([#250](https://github.com/ukaea/fds/issues/250)) ([d723ae3](https://github.com/ukaea/fds/commit/d723ae3858f9cf212f82c7cf125c7e676771afc4))
* Reject cycles in collection nesting ([#237](https://github.com/ukaea/fds/issues/237)) ([e59cf55](https://github.com/ukaea/fds/commit/e59cf55a4d8af6ba3408859e8f06fbc846ede1cf))
* validate record renames before updating ([#236](https://github.com/ukaea/fds/issues/236)) ([6240309](https://github.com/ukaea/fds/commit/6240309acbd46179c88ad5cf5eddc2c62b7ac321))


### Documentation

* Badge only the CI check on main ([#247](https://github.com/ukaea/fds/issues/247)) ([850d95a](https://github.com/ukaea/fds/commit/850d95abf107d07b1d7842431f6e22de4391183a))
* Say dataset and collection names can be corrected ([#260](https://github.com/ukaea/fds/issues/260)) ([5fb5e0f](https://github.com/ukaea/fds/commit/5fb5e0f2103f8b42e43d32b151730ea1a3c24ad1))

## [0.0.9](https://github.com/ukaea/fds/compare/v0.0.8...v0.0.9) (2026-10-14)


### Features

* Show the FDS version in the UI footer ([#205](https://github.com/ukaea/fds/issues/205)) ([985fbe9](https://github.com/ukaea/fds/commit/985fbe9814c0f1ee7aab60c3b4f5481ff1647c39))


### Bug Fixes

* Stop paged lists requesting their first page without end ([#203](https://github.com/ukaea/fds/issues/203)) ([53c528a](https://github.com/ukaea/fds/commit/53c528a9e973f1e261c15381427e9aaf312b47a0))

## [0.0.8](https://github.com/ukaea/fds/compare/v0.0.7...v0.0.8) (2026-10-13)


### ⚠ BREAKING CHANGES

* GET /v1/collections and GET /v1/devices/{device}/collections now also return the collections attached below them; pass scope=global and scope=device respectively for the previous results. GET /v1/sources/{name}/collections is removed; use GET /v1/collections?source={name} instead.

### Features

* Find simulation runs and their data without starting from a shot ([8b01b44](https://github.com/ukaea/fds/commit/8b01b446ab2bd0d9bdd6ae3542c5267deb1b6620))
* Let a distribution declare the schema it conforms to ([#189](https://github.com/ukaea/fds/issues/189)) ([8838b7f](https://github.com/ukaea/fds/commit/8838b7fa6a469c56fb2646ddf11082be31531b9f))


### Bug Fixes

* Check read access on runs ([#202](https://github.com/ukaea/fds/issues/202)) ([71b55d1](https://github.com/ukaea/fds/commit/71b55d1204c3f254584c23f0e6035f719bbed1c9))
* Return collection membership resources from POST endpoints ([#82](https://github.com/ukaea/fds/issues/82)) ([1046b59](https://github.com/ukaea/fds/commit/1046b590c039dd590fa3cf03eba9db0860db6458))


### Performance Improvements

* Build list responses in a fixed number of queries ([#193](https://github.com/ukaea/fds/issues/193)) ([bdbff60](https://github.com/ukaea/fds/commit/bdbff60b8d093ff275e2c39b92ad069191937937))
* Resolve a short list's read policies together ([#196](https://github.com/ukaea/fds/issues/196)) ([3a0f3c7](https://github.com/ukaea/fds/commit/3a0f3c7338f83b0214ce74819691e05ff36eb807))
* Resolve annotations, references and coverage in a fixed number of queries ([#198](https://github.com/ukaea/fds/issues/198)) ([f5855eb](https://github.com/ukaea/fds/commit/f5855ebfeecb8b240302e91d496d529574df15a4))

## [0.0.7](https://github.com/ukaea/fds/compare/v0.0.6...v0.0.7) (2026-10-08)


### Features

* Accept Entra ID app roles as scopes ([7ff7bcd](https://github.com/ukaea/fds/commit/7ff7bcd206648302ef4acdacf01ddb7144def18d))


### Bug Fixes

* Accept no scopes from an issuer that lists none ([#152](https://github.com/ukaea/fds/issues/152)) ([d6c6aeb](https://github.com/ukaea/fds/commit/d6c6aeb4147e4300e7b38edd41fb7f5dda74d27e))
* Check read access on a collection's activity ([d0f8e88](https://github.com/ukaea/fds/commit/d0f8e883b49fe8ea2a1d05a0ffb76ec2e7405b8b))
* Choose the storage provider by URL scheme as well as endpoint ([#167](https://github.com/ukaea/fds/issues/167)) ([9aaa5e4](https://github.com/ukaea/fds/commit/9aaa5e4cf3937243823c2d8f652f4b295de92c07))
* Drop the per-distribution access level ([aa0d2be](https://github.com/ukaea/fds/commit/aa0d2be5817c110ca2edc696ce9fa93ad294c272))
* Leave npm out of the UI runtime image ([#143](https://github.com/ukaea/fds/issues/143)) ([b19b9a4](https://github.com/ukaea/fds/commit/b19b9a4033b7aeccd2c77e4bcb00d9852ff8d1f5))
* Let CodeQL parse the base service ([#140](https://github.com/ukaea/fds/issues/140)) ([767cd1d](https://github.com/ukaea/fds/commit/767cd1dfed5e90cf8ef39e6e66f47869c9667d69))
* Name activity link removals in the audit log ([#173](https://github.com/ukaea/fds/issues/173)) ([4f6e7f3](https://github.com/ukaea/fds/commit/4f6e7f37d7f20aabada917467580bf81aa94dc94))
* Record restricted shot reads in the audit trail ([#159](https://github.com/ukaea/fds/issues/159)) ([fe159a6](https://github.com/ukaea/fds/commit/fe159a65cb29228eae43f8aacb1694dda7a128ee))
* Return Azure and GCS storage options for single datasets ([#166](https://github.com/ukaea/fds/issues/166)) ([6b2a64d](https://github.com/ukaea/fds/commit/6b2a64d03006d5bb009ece2329f352397e3aa416))
* Upgrade Alpine packages in the UI image ([#180](https://github.com/ukaea/fds/issues/180)) ([69b03ef](https://github.com/ukaea/fds/commit/69b03efabd3c4ac11edb26d17cbe91f25c94a2bd))
* Vend Azure credentials for abfss:// and account-named URLs ([#168](https://github.com/ukaea/fds/issues/168)) ([9b4aa61](https://github.com/ukaea/fds/commit/9b4aa615515040061a846da4fa2b86729c045a02))

## [0.0.6](https://github.com/ukaea/fds/compare/v0.0.5...v0.0.6) (2026-10-06)


### Features

* Draw the provenance graph from the published JSON-LD ([#131](https://github.com/ukaea/fds/issues/131)) ([a9284fa](https://github.com/ukaea/fds/commit/a9284fab82fd143bc137aa1e291a76f04e5db8ca))
* Let a distribution name its group within a file ([#136](https://github.com/ukaea/fds/issues/136)) ([8205090](https://github.com/ukaea/fds/commit/82050904be380d6921e15ad7c0fe520c3026f2c3))
* Load the zarr viewer faster and draw heatmaps to scale ([#135](https://github.com/ukaea/fds/issues/135)) ([b73bfd4](https://github.com/ukaea/fds/commit/b73bfd48cf5a6960d892277d504ee385e3c8d026))

## [0.0.5](https://github.com/ukaea/fds/compare/v0.0.4...v0.0.5) (2026-10-05)


### Features

* Find a shot by ID on the device page ([#123](https://github.com/ukaea/fds/issues/123)) ([efb6898](https://github.com/ukaea/fds/commit/efb68989fd53295fec38c85815896908218aaca4))
* Record a persistent identifier on citable records ([#128](https://github.com/ukaea/fds/issues/128)) ([a36ea37](https://github.com/ukaea/fds/commit/a36ea3746cd2d422713c3e5c8b22775c48bc7e01))
* Rework the dataset page ([#130](https://github.com/ukaea/fds/issues/130)) ([9b528cd](https://github.com/ukaea/fds/commit/9b528cd39a86e7f53130f45ca49e25f4a13354ad))
* Say why a shot cannot be shown ([#126](https://github.com/ukaea/fds/issues/126)) ([6ba35cd](https://github.com/ukaea/fds/commit/6ba35cd01f8baf2dcfd8289a61c60a3a9cca7aa3))


### Bug Fixes

* Match the shot property filter only on readable shots ([#125](https://github.com/ukaea/fds/issues/125)) ([f2e34a5](https://github.com/ukaea/fds/commit/f2e34a5d846c8838ae53b126cf2588c5eb70b003))
* Update records with PATCH, not PUT ([#129](https://github.com/ukaea/fds/issues/129)) ([bb1a314](https://github.com/ukaea/fds/commit/bb1a314e79de2a67611b1dc187d5d0c6782c2b49))

## [0.0.4](https://github.com/ukaea/fds/compare/v0.0.3...v0.0.4) (2026-10-04)


### Features

* Add the FDS logo and brand colours to the UI and docs ([#121](https://github.com/ukaea/fds/issues/121)) ([8f97995](https://github.com/ukaea/fds/commit/8f97995742e6db2862d57daa0decdce0f29d67d9))
* Show member collections and rework the collection page ([#118](https://github.com/ukaea/fds/issues/118)) ([a21d6c4](https://github.com/ukaea/fds/commit/a21d6c42dbaa92ca3b3b1ebb7b4822035d96f649))

## [0.0.3](https://github.com/ukaea/fds/compare/v0.0.2...v0.0.3) (2026-10-04)


### Features

* Apply read access in the query so pages are exact ([#117](https://github.com/ukaea/fds/issues/117)) ([029972e](https://github.com/ukaea/fds/commit/029972e686d8d765a51aceba0cd3df3d71c5aaba))
* Bound list paging parameters ([#114](https://github.com/ukaea/fds/issues/114)) ([4ad4fb4](https://github.com/ukaea/fds/commit/4ad4fb4432ef06ddad732b8a35c1d03074b0c2aa))
* List collections by scope in the UI ([#116](https://github.com/ukaea/fds/issues/116)) ([43d1f9d](https://github.com/ukaea/fds/commit/43d1f9d942bc998c4a62a740a58235686f5c8aa7))
* Page collection membership ([#112](https://github.com/ukaea/fds/issues/112)) ([540e01d](https://github.com/ukaea/fds/commit/540e01dad191c7d962c20a14f0a81979e6b0a75a))

## [0.0.2](https://github.com/ukaea/fds/compare/v0.0.1...v0.0.2) (2026-10-02)


### Features

* Publish FDS's own dates on a catalogue record ([#102](https://github.com/ukaea/fds/issues/102)) ([4239fd3](https://github.com/ukaea/fds/commit/4239fd35452f8dc0714e8e054a28e95c0dc03dcb))
* Side-panel filters, descriptions, endless scroll and a theme switch ([#104](https://github.com/ukaea/fds/issues/104)) ([7c9efca](https://github.com/ukaea/fds/commit/7c9efca17163dabfa69713b1470b55431276909c))


### Bug Fixes

* Keep when FDS listed a record out of callers' hands ([#103](https://github.com/ukaea/fds/issues/103)) ([8c96f39](https://github.com/ukaea/fds/commit/8c96f39657a4fa2e34d02fd4ee01eef4a47c8bf9))
* Store and return datetimes in UTC ([#99](https://github.com/ukaea/fds/issues/99)) ([ea8e560](https://github.com/ukaea/fds/commit/ea8e560de461c7669fe8d3129d4bac3aea8cc0b3))
