# rerender.py PLUGIN_DIR HOME SESSION_ID CONTEXT_JSON OUT_JSON [UNTIL_TS] : rebuild the hikae block from the stored transcript with the
# current plugin code (scratch in-memory store, nothing in HOME is written) and put it in place of the block in a captured context.
import importlib.util, json, os, re, sqlite3, sys
plugin, home, sid, ctx_in, ctx_out = sys.argv[1:6]
os.environ["HERMES_HOME"] = home
spec = importlib.util.spec_from_file_location("kohako_hikae", os.path.join(plugin, "__init__.py"), submodule_search_locations=[plugin])
mod = importlib.util.module_from_spec(spec); sys.modules["kohako_hikae"] = mod; spec.loader.exec_module(mod)
core = sys.modules["kohako_hikae.core"]
body = json.load(open(ctx_in))
old = None
for m in body["messages"]:
    if m.get("role") == "user" and isinstance(m.get("content"), str) and "[控え（" in m["content"]:
        old = m
assert old is not None, "no block in context"
rows = [r for r in mod._read_rows(sid)]
# only messages that existed when the block was injected (before the carrier user message)
carrier_text = re.sub(r"\n*\[控え（.*", "", old["content"], flags=re.S)
carrier_ts = min(r.timestamp for r in rows if r.role == "user" and isinstance(r.content, str) and r.content.startswith(carrier_text[:60]))
hist = [h for h, r in zip(mod._rows_as_history(rows), rows) if r.timestamp < carrier_ts]
store = core.Store(sqlite3.connect(":memory:"), core.Config(scan_tail=10**9))
store.scan("c", hist)
new = store.render("c")
old["content"] = carrier_text + "\n\n" + new
json.dump(body, open(ctx_out, "w"), ensure_ascii=False)
print(new); print("bytes", len(new.encode()))
