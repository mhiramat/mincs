#!/bin/sh
# description: Test marten import with modern manifest.json and legacy docker archives

export MINCS_DIR="$SHARED_DIR/docker_import_test"
rm -rf "$MINCS_DIR"
mkdir -p "$MINCS_DIR"

WORK=$(mktemp -d "$SHARED_DIR/dkr-XXXXXX")

# 1. Create a modern manifest.json-style docker save archive (.tar.gz)
mkdir -p "$WORK/modern/layerdata" "$WORK/modern/blobs/sha256"
echo "modern-hello" > "$WORK/modern/layerdata/hello.txt"
(cd "$WORK/modern/layerdata" && tar cf "$WORK/modern/blobs/sha256/1111222233334444555566667777888899990000aaaabbbbccccddddeeeeffff" .)
cat > "$WORK/modern/manifest.json" << 'EOF'
[{"Config":"config.json","RepoTags":["testrepo/modernapp:v1"],"Layers":["blobs/sha256/1111222233334444555566667777888899990000aaaabbbbccccddddeeeeffff"]}]
EOF
(cd "$WORK/modern" && tar czf "$WORK/modern.tar.gz" manifest.json blobs)

./marten import "$WORK/modern.tar.gz"
./marten li | grep -q "modernapp"
IDIR=$(./libexec/minc-farm idir modernapp)
test "$(cat "$IDIR/root/hello.txt")" = "modern-hello"

# 2. Create a legacy repositories-style docker archive (.tar.gz)
L_ID="aaaabbbbccccddddeeeeffff0000111122223333444455556666777788889999"
mkdir -p "$WORK/legacy/$L_ID" "$WORK/legacy/layerdata"
echo "legacy-hello" > "$WORK/legacy/layerdata/legacy.txt"
(cd "$WORK/legacy/layerdata" && tar cf "$WORK/legacy/$L_ID/layer.tar" .)
echo '{"parent": null}' > "$WORK/legacy/$L_ID/json"
cat > "$WORK/legacy/repositories" << EOF
{"legacyapp":{"latest":"$L_ID"}}
EOF
(cd "$WORK/legacy" && tar czf "$WORK/legacy.tar.gz" repositories "$L_ID")

./marten import "$WORK/legacy.tar.gz"
./marten li | grep -q "legacyapp"
LDIR=$(./libexec/minc-farm idir legacyapp)
test "$(cat "$LDIR/root/legacy.txt")" = "legacy-hello"

rm -rf "$WORK" "$MINCS_DIR"
