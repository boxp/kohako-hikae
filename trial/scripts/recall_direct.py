# recall_direct.py PLUGIN_DIR HOME SESSION_ID QUERY... : call the plugin's recall search directly (read-only) and print the hits
import importlib.util, json, os, sys
plugin, home, sid = sys.argv[1:4]
os.environ["HERMES_HOME"] = home
spec = importlib.util.spec_from_file_location("kohako_hikae", os.path.join(plugin, "__init__.py"), submodule_search_locations=[plugin])
mod = importlib.util.module_from_spec(spec); sys.modules["kohako_hikae"] = mod; spec.loader.exec_module(mod)
core = sys.modules["kohako_hikae.core"]
lines = mod._lines_for_recall(sid)
for q in sys.argv[4:]:
    out = core.search(lines, q, core.Config())
    print(f"query={q!r} total={out['total']} partial={out['partial']}")
    for r in out["results"][:3]:
        print("   -", r["ref"], r["role"], r["tool"], "|", r["snippet"][:90].replace("\n", " "))
