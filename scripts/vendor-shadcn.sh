#!/usr/bin/env bash
# Vendors shadcn/ui (new-york-v4) component sources from the shadcn GitHub repo.
# Used because the sandbox proxy blocks ui.shadcn.com; `npx shadcn add <name>` works the same on a normal network.
set -euo pipefail
R=https://raw.githubusercontent.com/shadcn-ui/ui/main/apps/v4/registry/new-york-v4
cd "$(dirname "$0")/../apps/web/src"
mkdir -p components/ui hooks lib
fetch() { # $1 = path in registry, $2 = destination
  curl -fsSL "$R/$1" | sed -e 's#@/registry/new-york-v4/ui/#@/components/ui/#g' \
    -e 's#@/registry/new-york-v4/lib/#@/lib/#g' -e 's#from "cn"#from "@/lib/utils"#' -e 's#@/registry/new-york-v4/hooks/#@/hooks/#g' > "$2"
  echo "ok $2"
}
fetch hooks/use-mobile.ts hooks/use-mobile.ts
for c in "$@"; do fetch "ui/$c.tsx" "components/ui/$c.tsx" || echo "MISSING $c"; done
