# Archify schemas

Copies of four JSON Schemas from [Archify](https://github.com/tt-a1i/archify) release v3.3.4
(commit 0bca221f87be336615c56f1e93dcb16a038e5ec7), Apache-2.0; see LICENSE and NOTICE.

The unit tests check every converted diagram against them offline. The sandbox runs the Archify
CLI from the same release, and that run decides whether a blueprint passes. Update the schemas
together with `ARCHIFY_COMMIT` in `sandbox/Dockerfile`.
