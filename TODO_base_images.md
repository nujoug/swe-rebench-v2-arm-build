# Remaining Base Image Builds

## Still failing: scala_base (14 tasks blocked)
- Dockerfile: `base_dockerfiles/Dockerfile_scala`
- Issue: `exec /bin/sh: exec format error` during `pip3 install solc-select`
- Root cause: `debian:bookworm-slim` ARM build under QEMU; even with binfmt registered, buildkit cached layers from before registration
- Fix to try: `docker builder prune` then rebuild, or use `docker buildx create --use` with a new builder that has QEMU support
- Command: `python3 scripts/build_all_arm_bases.py --platform linux/arm64 --only scala_base`

## All other 34 base images: BUILT OK
c, clojure_base, csharp_base, dart_base, elixir_base,
go_1.18.10, go_1.19.13, go_1.20.14, go_1.21.13, go_1.22.12, go_1.23.8,
java_11, java_17, java_21, julia_base, kotlin-jdk-11, kotlin-jdk-21,
lua_base, node_16, node_20, ocaml_base, php_8.3.16, php:8.3.16,
python_base_310, python_base_37, r_base,
rust_1.77, rust_1.78, rust_1.79, rust_1.81, rust_1.83, rust_1.84,
swift_base
