#!/usr/bin/env bash
# Export only approved publishing resources, never CLI homes or developer skills.
set -euo pipefail
rules="$(realpath -e "${1:?path to zoouslugi_ai_rules required}")"
skills="$(realpath -e "${2:?path to shared content skills required}")"
out="${3:-.runtime/server-materials}"
[[ ! -e "$out" ]] || { echo "Destination already exists: $out" >&2; exit 1; }
mkdir -p "$(dirname "$out")"
tmp="$(mktemp -d "$(dirname "$out")/.materials.XXXXXXXX")"
trap 'rm -rf "$tmp"' EXIT
mkdir -p "$tmp/rules" "$tmp/visual-skills"

copy_tree() {
    local from="$1" to="$2"
    shift 2
    (
        cd "$from"
        for item in "$@"; do [[ "$(realpath -e "$item")" == "$from/$item" ]]; done
        find "$@" \( -name ".*" -o -name node_modules -o -name __pycache__ \
            -o -iname "credentials*" -o -iname "secrets*" -o -iname "auth.json" \
            -o -iname "token.json" -o -iname "tokens.json" -o -iname "cookies*" \) -prune -o \
            -type f -links 1 \( -name "*.md" -o -name "*.json" -o -name "*.js" -o -name "*.mjs" \
            -o -name "*.ts" -o -name "*.py" -o -name "*.css" -o -name "*.html" \
            -o -name "*.svg" -o -name "*.png" -o -name "*.webp" -o -name "*.woff2" \
            -o -name "*.cjs" -o -name "*.sh" -o -name "*.tsx" -o -name "*.txt" \
            -o -name "*.mp3" -o -name "*.yaml" \
            -o -name "LICENSE*" \) -print0 |
            tar --null --no-recursion -T - -cf -
    ) | tar -xf - -C "$to"
}
for file in AGENTS.md project_essence.md product_facts.md strategy.md voice.md brand.md formats.md workflow_qa.md; do
    [[ -f "$rules/$file" && ! -L "$rules/$file" ]]
    install -m 644 "$rules/$file" "$tmp/rules/$file"
done
copy_tree "$rules" "$tmp/rules" design-preview pet_knowledgebase references/design.md
selected=(hyperframes hyperframes-core hyperframes-animation hyperframes-keyframes hyperframes-creative
          hyperframes-cli hyperframes-registry hyperframes-studio)
copy_tree "$skills" "$tmp/visual-skills" "${selected[@]}"
for name in "${selected[@]}"; do test -s "$tmp/visual-skills/$name/SKILL.md"; done
(
    cd "$tmp"
    find rules visual-skills -type f -print0 | LC_ALL=C sort -z | xargs -0 sha256sum > SHA256SUMS
    expected=5ca67835de501fb519c4c28decbdc73d6e62ef0f5352c73bbd5bbc1b926ee848
    # Verify against the original release manifest after normalizing the mount name.
    actual="$(sed -n 's/  visual-skills\//  skills\//p' SHA256SUMS | sha256sum)"
    [[ "${actual%% *}" == "$expected" ]] || {
        echo "Shared skills differ from the approved release." >&2; exit 1; }
)
chmod -R a+rX "$tmp"
mv -T "$tmp" "$out"
echo "Materials: $out"
