// What the names of a formula are, and what may be typed for each. The model says what the names that it reads already mean
// (model.names); every other name that a formula here can read is in the server's list (GET names, ui/formula_names.py), which is
// asked for when a formula is opened. A formula is a term, an attribute, a rule of what is on offer, or a prepared column:
// the last is worked out for the choosers alone, so it reads their columns by bare names, and no coefficient. Two settings are
// written here as well: an end of the way that the skims are read for ("end"), and the time of day for that ("period").
import { createContext, useContext, useEffect, useMemo, useState } from "./vendor/preact-htm.js";
import { api } from "./common.js";
import { callAround, comparedWith, pieces } from "./syntax.js";

export const Spec = createContext({});  // {id, file, view, pick}: the step on the page, which of its specs is open, how names show and what changes that

const lists = new Map();  // a spec -> {model, got}: what the server said, for the model as it was then
const COUNTS = new Set(["count", "sum", "mean", "any"]);  // these work on the rows that belong to a chooser
const NOBODY = { word: "", icon: "table", tint: "here" };
export const COEF = { word: "coefficient", icon: "beta", tint: "coef" };

export function useNames(model, section) {
  const { id, file } = useContext(Spec), key = `${id}|${file || ""}`, held = lists.get(key);
  const [, drawn] = useState(0), [failed, setFailed] = useState(false);
  useEffect(() => {
    let here = true;
    if (!held || held.model !== model) {
      api(`names?id=${encodeURIComponent(id)}${file ? `&file=${encodeURIComponent(file)}` : ""}`)
        .then((got) => { lists.set(key, { model, got }); if (here) drawn((n) => n + 1); }, () => { if (here) setFailed(true); });  // the names that the model reads are known without it
    }
    return () => { here = false; };
  }, [key, model]);
  const names = useMemo(() => new Names(model, held ? held.got : null, section), [model, held, section]);
  names.there = names.whole || failed;  // nothing more is to come
  return names;
}

export const bare = (coef) => coef.replace(/^coef(ficient)?_/, "").replace(/_/g, " ").trim() || coef;  // a coefficient in words: coef_drivers_2 is drivers 2
const last = (name) => name.slice(name.lastIndexOf(".") + 1);
const headOf = (name) => name.slice(0, Math.max(0, name.lastIndexOf(".")));

export class Names {
  constructor(model, got = null, section = "terms") {
    const prepare = section === "prepare", by = (list) => new Map((list || []).map((x) => [x.name, x]));
    Object.assign(this, { model, got, section, prepare, whole: !!got });
    this.whose = { ...model.whose, ...(got && got.whose) };
    this.places = !got ? [] : prepare ? got.prepared.places : got.places;
    this.columns = new Map(Object.entries(got ? got.columns : {}).map(([table, list]) => [table, by(list)]));
    this.functions = by(got && got.functions.filter((f) => prepare || !f.prepare));
    this.constants = by(got && got.constants);
    this.each = by(got && got.each);
    this.rows = by(prepare && got && got.prepared.rows);
    // what a setting takes in place of a formula
    // and the fixed values that the spec has, which show before the list is there, and where this machine has no skims
    const fixed = (end) => Object.values(model.names).filter((m) => m.kind === "fixed" && (m.whose === "zones") === end)
      .map((m) => ({ name: m.label, word: m.word, whose: m.whose, says: m.says }));
    this.given = by(section === "end" ? [...fixed(true), { name: "alt", word: "each alternative", whose: "zones", says: "Each of the zones to choose from" }] :
      section === "period" ? [...(got ? got.periods : []), ...fixed(false)].map((p) => ({ ...p, whose: "fixed", says: p.says || "This time of day for all of them" })) : []);
    // the model's own names, as a formula here writes them. The attributes are worked out later than the prepared columns
    const own = (got ? got.own : []).filter((x) => !prepare || x.name.startsWith("chooser."));
    this.own = by(prepare ? own.map((x) => ({ ...x, name: last(x.name) })) : own);
    this.found = new Map();
  }

  // ------------------------------------------------------------------ what a name is
  // {name, word, says, look: whose data it is, holds, unit, codes: a value as it is written -> what it means, ...}, or null
  at(name) {
    if (!this.found.has(name)) this.found.set(name, this.find(name));
    return this.found.get(name);
  }
  find(name) {
    if (this.given.has(name)) return this.entry(name, this.given.get(name));
    const read = this.model.names[name] || (this.prepare && this.model.names[`chooser.${name}`]) || null;
    const more = this.own.get(name) || this.column(name) || this.constant(name) || null;
    if (!more && (!read || read.nowhere)) return null;  // the model names it, and nothing has it
    return this.entry(name, { ...more, ...(read && { word: read.word, whose: read.whose, codes: read.codes }), ...(read && !more && { says: read.says, value: read.value }) }, !!read);
  }
  entry(name, x, used = false) {
    return { ...x, name, used, codes: x.codes || {}, late: x.late || [], look: this.whose[x.whose || ""] || NOBODY };
  }
  // a column of a place: person.age, od.TIME, od.TIME__AM (at one period) and od[alt].TIME (each option's own)
  column(name) {
    const head = headOf(name), leg = /^(\w+)\[/.exec(head), tail = last(name);
    const place = this.places.find((p) => p.name === (leg ? leg[1] : head));
    if (!place) return null;
    const list = leg ? this.each : this.columns.get(place.table), [base, period] = tail.split("__");
    const c = list && (list.get(tail) || place.table === "skims" && period && list.get(base));
    if (!c) return null;
    const more = [place.which, period && c.name === base ? period : "", leg ? "of the alternative" : ""].filter(Boolean);
    return { ...c, whose: place.table, word: [c.word, ...more].join(", "), says: (place.over || {})[tail] || c.says, column: `${place.table}.${tail}` };
  }
  constant(name) {
    const c = name.startsWith("c.") && this.constants.get(name.slice(2));
    return c ? { ...c, whose: "constants" } : null;
  }
  // What the piece at i is, where it stands. In count(members, age > 17) a name is a column of the rows that are counted
  piece(ps, i) {
    const name = ps[i].t, rows = this.counted(ps, i);
    if (!rows) return this.at(name);
    if (rows.name === name) return this.entry(name, { word: rows.table.replace(/_/g, " "), whose: rows.table, says: rows.says });
    const c = (this.columns.get(rows.table) || new Map()).get(name);
    return c ? this.entry(name, { ...c, whose: rows.table, column: `${rows.table}.${name}` }) : null;
  }
  counted(ps, i) {
    const call = this.prepare && callAround(ps, i);
    return call && COUNTS.has(call.name) ? this.rows.get((ps[call.from + 1] || ps[i]).t) || null : null;
  }

  // What the file has for a name as it is typed: hh.num_workers is chooser.num_workers where a household chooses, and so is
  // workers, what it is called, when nothing else is. null: no name
  canonical(typed) {
    if (this.at(typed)) return typed;
    const tail = last(typed), head = headOf(typed), full = (p) => p.name ? `${p.name}.${tail}` : tail;
    const place = head && this.place(head);
    if (head && !place) return null;
    const found = (place ? [place] : this.places.filter((p) => p.near)).map(full).find((name) => this.at(name));
    if (!found && !head) {
      const called = this.every.filter((x) => (x.word || "").toLowerCase() === typed.toLowerCase());
      return called.length === 1 ? called[0].name : null;
    }
    if (found || !place) return found || null;
    const own = [...this.own.values()].find((x) => (x.whose || "") === place.table && last(x.name) === tail);  // a prepared column of theirs
    return own ? own.name : null;
  }
  place = (head) => this.places.find((p) => p.typed.includes(head)) || this.places.find((p) => p.name === head) || null;
  // the shortest that may be typed for a name, which is how the page writes it: hh.num_workers. It leads back to that name
  short(name) {
    const place = name.includes("[") ? null : this.places.find((p) => p.name === headOf(name));
    const typed = place && place.typed.length && place.name ? `${place.typed[0]}.${last(name)}` : name;
    return this.canonical(typed) === name ? typed : name;
  }

  // ------------------------------------------------------------------ all of them, for the list
  // the columns of a place, and the names that the spec makes itself of its data; each column once, by the name it goes by here
  of(place) {
    const own = [...this.own.values()], twice = new Set(own.map((x) => x.same).filter(Boolean));
    const mine = own.filter((x) => place.name && headOf(x.name) === place.name || (x.whose || "") === place.table && place.table && this.first(place));
    const theirs = [...(this.columns.get(place.table) || new Map()).keys()].map((c) => place.name ? `${place.name}.${c}` : c);
    return [...mine.map((x) => x.name), ...theirs.filter((name) => !twice.has(name) && !this.own.has(name))].map((name) => this.at(name)).filter((x) => x && !x.late.length);
  }
  first = (place) => this.places.find((p) => p.table === place.table) === place;
  get every() {
    if (!this.all) {
      const out = new Map([...this.own.keys()].map((name) => [name, this.at(name)]));
      for (const p of this.places) if (p.near) for (const x of this.of(p)) out.set(x.name, x);
      this.all = [...out.values()].filter(Boolean);
    }
    return this.all;
  }

  // ------------------------------------------------------------------ the coefficients
  // those that a term reads or could: {name, key: how the terms read it, terms: which of them, rows: its lines in the file}
  get coefs() {
    if (!this.numbers) {
      const { terms, off, rows, sheet } = this.model, out = new Map();
      const add = (name) => out.get(name) || out.set(name, { name, key: null, terms: [], rows: [] }).get(name);
      for (const t of terms) for (const p of pieces(t.text)) if (p.k === "coef") { const c = add(p.name); c.key = c.key || p.key; if (c.terms.at(-1) !== t.index) c.terms.push(t.index); }
      for (const t of off) for (const p of pieces(t.text)) if (p.k === "coef") { const c = add(p.name); c.key = c.key || p.key; }  // that is switched off
      for (const i of [...((sheet && sheet.unused) || []), ...((sheet && sheet.elsewhere) || []).map((x) => x.row)]) add(rows[i].name);  // not the scale of a nest, which a term does not read
      for (const r of rows) if (out.has(r.name)) out.get(r.name).rows.push(r);
      const keys = new Map();
      for (const c of out.values()) if (c.key) keys.set(c.key.join(", "), (keys.get(c.key.join(", ")) || 0) + 1);
      const most = [...keys].sort((a, b) => b[1] - a[1])[0];
      this.usual = most ? most[0].split(", ").filter(Boolean) : this.model.columns.some((c) => c !== "value") ? ["alt"] : [];
      for (const c of out.values()) c.key = c.key || (c.rows.some((r) => r.index) === this.usual.some((k) => k !== "alt") ? this.usual : c.rows.some((r) => r.values.value) ? [] : ["alt"]);
      this.numbers = out;
    }
    return this.numbers;
  }
  get usualKey() { return this.coefs && this.usual; }
  // How a new number is read in a term that has the pieces ps: by option where nothing else there differs from one option to the
  // next, as the same amount for all of them changes no choice; and by the index that most such numbers have
  keyFor(ps) {
    if (!this.model.columns.some((c) => c !== "value")) return this.usualKey;
    const each = !ps.some((p) => p.k === "name" ? this.varies(p.t) : p.k === "coef" && p.key.includes("alt")), count = new Map();
    for (const { key, terms } of this.coefs.values()) if (terms.length && key.includes("alt") === each) count.set(key.join(), { key, n: (count.get(key.join()) || { n: 0 }).n + 1 });
    return [...count.values()].sort((a, b) => b.n - a.n).map((x) => x.key)[0] || (each ? ["alt"] : []);
  }
  varies(name, seen = new Set()) {  // an attribute that is given option by option, or worked out from one
    if (/\[/.test(name) || name.startsWith("alt.")) return true;
    if (seen.has(name)) return false;
    seen.add(name);
    return this.model.parts.some((p) => p.section === "attributes" && p.name === name && (p.under || pieces(p.text).some((x) => x.k === "name" && this.varies(x.t, seen))));
  }
  has = (coef) => this.model.rows.some((r) => r.name === coef);
  // the coefficient that is meant by what is typed after p.: drivers_2 is coef_drivers_2, when no other is called that
  coef(typed) {
    if (this.has(typed) || this.coefs.has(typed)) return typed;
    const called = [...this.coefs.keys()].filter((name) => bare(name) === bare(typed));
    return called.length === 1 ? called[0] : typed;
  }

  // the values that the other formulas of the model compare a name with -> where: "term 4"
  values(x) {
    if (!this.compared) {
      this.compared = new Map();
      const see = (text, where, prepare) => {
        const ps = pieces(text);
        ps.forEach((p, i) => {
          const of = p.k === "num" ? ps[comparedWith(ps, i)] : null, sign = i && ps[i - 1].t === "-" ? "-" : "";
          const read = of && of.k === "name" && (this.model.names[prepare ? `chooser.${of.t}` : of.t] || this.model.names[of.t]);
          for (const key of read ? [of.t, last(of.t), read.column && read.column.join(".")] : []) {
            if (!key) continue;
            const at = this.compared.get(key) || this.compared.set(key, new Map()).get(key);
            if (!at.has(sign + p.t)) at.set(sign + p.t, where);
          }
        });
      };
      for (const t of this.model.terms) see(t.text, `term ${t.index + 1}`);
      for (const p of this.model.parts) if (p.tokens.length) see(p.text, p.name || p.under, p.section === "prepare");
    }
    return this.compared.get(x.name) || this.compared.get(x.column) || this.compared.get(last(x.name)) || new Map();
  }
}
