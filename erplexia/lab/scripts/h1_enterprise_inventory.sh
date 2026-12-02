#!/usr/bin/env bash
# H1 — inventory of the Odoo 19 Enterprise AI modules.
# Run in the Odoo.sh shell of the lab DEVELOPMENT branch (read-only, changes nothing):
#   bash h1_enterprise_inventory.sh > h1_inventory.txt 2>&1
# Then attach h1_inventory.txt. It contains module metadata and code locations,
# not Enterprise source code.
set -u
ENT="${ENT:-$HOME/src/enterprise}"
echo "# H1 inventory $(date -u +%FT%TZ)"
echo "enterprise_commit: $(git -C "$ENT" rev-parse HEAD 2>/dev/null || echo unknown)"
mods=$(ls "$ENT" | grep -E '^ai($|_)' | sort)
echo "ai_modules: $(echo "$mods" | wc -l)"
for m in $mods; do
  python3 - "$ENT/$m/__manifest__.py" "$m" <<'PY'
import ast, sys
d = ast.literal_eval(open(sys.argv[1]).read())
print(f"- {sys.argv[2]} | v={d.get('version')} | lic={d.get('license')} | auto={d.get('auto_install')} | depends={d.get('depends')}")
PY
done
echo; echo "## models (_name / _inherit) in ai*"
grep -rhoE "_(name|inherit) = ['\"][a-z0-9_.]+['\"]" "$ENT"/ai*/models/*.py 2>/dev/null | sort | uniq -c | sort -rn | head -80
echo; echo "## server action fields added by ai* (what 'Use in AI' is called)"
grep -rn "_inherit = ['\"]ir.actions.server['\"]" -l "$ENT"/ai*/models 2>/dev/null | while read -r f; do
  echo "file: ${f#$ENT/}"; grep -nE "^\s+[a-z_]+ = fields\." "$f" | head -30; done
echo; echo "## how a tool receives its arguments"
grep -rnE "ai_tool|use_in_ai|_ai_tool|tool_call|arguments|ai_schema|parameters" "$ENT"/ai*/models/*.py 2>/dev/null | grep -v "^\s*#" | head -60
echo; echo "## providers"
grep -rnE "openai|gemini|anthropic|mistral|api_base|base_url|iap" "$ENT"/ai*/models/*.py "$ENT"/ai*/utils/*.py 2>/dev/null | head -40
echo; echo "## routes"
grep -rnE "@http.route|route\(" "$ENT"/ai*/controllers/*.py 2>/dev/null | head -40
echo; echo "## agents / topics shipped as data"
grep -rlE "model=\"ai\.(agent|topic)" "$ENT"/ai*/data 2>/dev/null | head -20
