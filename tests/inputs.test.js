import { test } from "node:test";
import assert from "node:assert/strict";
import { parseCSV, leadsFromCSV } from "../engine/csv.js";
import { parseAvoidWords, parseOffers, checkBrandFiles, brandBlock } from "../engine/brand.js";
import { parseCompetitors, buildSystem, LEAD_INSTRUCTIONS } from "../engine/prompts.js";
import { SAMPLE } from "../sample/data.js";

test("parseCSV handles quotes, commas inside quotes, escaped quotes and CRLF", () => {
  const rows = parseCSV('a,b,c\r\n"x, y","say ""hi""",z\r\n');
  assert.deepEqual(rows, [["a", "b", "c"], ["x, y", 'say "hi"', "z"]]);
});

test("the practice lead list parses into 5 leads", () => {
  const { leads, warnings } = leadsFromCSV(SAMPLE.leadsCsv);
  assert.equal(leads.length, 5);
  assert.equal(warnings.length, 0);
  assert.equal(leads[3].name, "Lena Fischer");
  assert.equal(leads[3].notes, "Just raised Series A");
});

test("columns can be in any order and any case; Email is optional", () => {
  const { leads } = leadsFromCSV("notes,NAME,Company,role,Source,email\nHi,Ann,Acme,CEO,Meetup,ann@acme.test\n");
  assert.equal(leads[0].name, "Ann");
  assert.equal(leads[0].email, "ann@acme.test");
});

test("with a Status column, only New rows are processed", () => {
  const csv = "Name,Company,Role,Source,Notes,Status\nA,Co,CEO,x,n,New\nB,Co,CEO,x,n,Contacted\nC,Co,CEO,x,n,new\n";
  const { leads, skipped } = leadsFromCSV(csv);
  assert.deepEqual(leads.map((l) => l.name), ["A", "C"]);
  assert.equal(skipped, 1);
});

test("missing columns give a clear message", () => {
  const { leads, warnings } = leadsFromCSV("Name,Company\nA,B\n");
  assert.equal(leads.length, 0);
  assert.match(warnings[0], /Missing columns: Role, Source, Notes/);
});

test("blank Notes are flagged and the template row is skipped", () => {
  const { leads, warnings } = leadsFromCSV("Name,Company,Role,Source,Notes\nA,Co,CEO,Meetup,\n[Full name],[Company name],[Role],[How],[Line]\n");
  assert.equal(leads.length, 1);
  assert.ok(warnings.some((w) => /no Notes/.test(w)));
  assert.ok(warnings.some((w) => /template/.test(w)));
});

test("the download template is a valid one-lead list", () => {
  assert.equal(leadsFromCSV(SAMPLE.templateCsv).leads.length, 1);
});

test("Avoid words come from the voice guide", () => {
  assert.deepEqual(parseAvoidWords(SAMPLE.brand["voice-guide.md"]), ["synergy", "revolutionary", "cutting-edge", "game-changer", "utilize"]);
  assert.deepEqual(parseAvoidWords("**Avoid:** foo, bar"), ["foo", "bar"]);
});

test("offers are read from ## headings with keywords unique to each", () => {
  const offers = parseOffers(SAMPLE.brand["offers.md"]);
  assert.deepEqual(offers.map((o) => o.name), ["Marketing Strategy Sprint", "Retainer - Fractional Marketing Lead"]);
  assert.ok(offers[0].keywords.includes("sprint"));
  assert.ok(offers[1].keywords.includes("fractional"));
  assert.ok(!offers[0].keywords.includes("marketing"));
});

test("brand file checks catch empty required files and a missing Avoid line", () => {
  assert.deepEqual(checkBrandFiles(SAMPLE.brand), []);
  const problems = checkBrandFiles({ ...SAMPLE.brand, "offers.md": "", "voice-guide.md": "# Voice\nBe direct." });
  assert.ok(problems.some((p) => /Offers/.test(p)));
  assert.ok(problems.some((p) => /Avoid/.test(p)));
});

test("the system prompt includes every brand file and caches the brand block", () => {
  const system = buildSystem(LEAD_INSTRUCTIONS, SAMPLE.brand);
  assert.equal(system.length, 2);
  assert.deepEqual(system[1].cache_control, { type: "ephemeral" });
  for (const name of Object.keys(SAMPLE.brand)) assert.ok(system[1].text.includes(`brand-brain/${name}`), name);
  assert.ok(brandBlock(SAMPLE.brand).includes("Weight LinkedIn content above website changes"), "refinements are included");
});

test("competitors parse from ## blocks or one per line", () => {
  assert.deepEqual(parseCompetitors(SAMPLE.competitors).map((c) => c.name), ["Animalz", "Siege Media", "Grow and Convert"]);
  assert.deepEqual(parseCompetitors("Acme Co | acme.com\n- Beta | beta.io").map((c) => c.name), ["Acme Co", "Beta"]);
  assert.deepEqual(parseCompetitors(""), []);
});
