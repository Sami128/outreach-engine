import { test } from "node:test";
import assert from "node:assert/strict";
import { checkEmail, checkSources, countWords, normalizeUrl, allPass } from "../engine/rules.js";
import { SAMPLE } from "../sample/data.js";

const brand = SAMPLE.brand;
const get = (checks, id) => checks.find((c) => c.id === id);

const good = {
  subject: "Congrats on the Series A",
  body: "Hey Lena - congrats on closing the Series A.\n\nI run 2-week Strategy Sprints for teams at this stage.\n\nWorth a 15-minute call?\n\nSami",
  icpMatch: "Yes",
};

test("all five recorded drafts pass every voice check", () => {
  for (const r of SAMPLE.recorded.leads) {
    const checks = checkEmail({ subject: r.output.subject, body: r.output.body, icpMatch: r.output.icp_match }, brand);
    assert.ok(allPass(checks), `${r.lead.name}: ${checks.filter((c) => !c.pass).map((c) => c.label).join(", ")}`);
  }
});

test("a clean draft passes", () => {
  assert.ok(allPass(checkEmail(good, brand)));
});

test("flags a body of 150 words or more", () => {
  const body = Array(150).fill("word").join(" ");
  assert.equal(get(checkEmail({ ...good, body }, brand), "word_limit").pass, false);
  assert.equal(get(checkEmail({ ...good, body: Array(149).fill("word").join(" ") }, brand), "word_limit").pass, true);
});

test("flags a subject longer than 6 words", () => {
  assert.equal(get(checkEmail({ ...good, subject: "One two three four five six seven" }, brand), "subject_length").pass, false);
});

test("flags Avoid-list words, including hyphenated ones and any case", () => {
  const c = get(checkEmail({ ...good, body: good.body.replace("Strategy Sprints", "Cutting-Edge Strategy Sprints") }, brand), "avoid_words");
  assert.equal(c.pass, false);
  assert.match(c.detail, /cutting-edge/);
  assert.equal(get(checkEmail({ ...good, body: good.body + "\nWe utilize data." }, brand), "avoid_words").pass, false);
});

test("does not flag Avoid words that only appear inside other words", () => {
  // "synergy" is banned; "synergistic" is a different word and should not trip the exact-word check.
  assert.equal(get(checkEmail({ ...good, body: good.body.replace("closing", "synergistic closing") }, brand), "avoid_words").pass, true);
});

test('flags a "hope this finds you well" opener', () => {
  const body = "Hi Lena - I hope this email finds you well.\n\nWorth a 15-minute call?";
  assert.equal(get(checkEmail({ ...good, body }, brand), "specific_opener").pass, false);
});

test("flags two questions in the closing call to action", () => {
  const body = "Hey Lena - congrats.\n\nWorth a call? Or should I send notes?\n\nSami";
  assert.equal(get(checkEmail({ ...good, body }, brand), "one_cta").pass, false);
});

test("flags pitching both offers", () => {
  const body = "Hey Lena - congrats.\n\nA Strategy Sprint or a Fractional retainer would both work.\n\nWorth a call?";
  const c = get(checkEmail({ ...good, body }, brand), "one_offer");
  assert.equal(c.pass, false);
  assert.match(c.detail, /Sprint.*Fractional|Fractional.*Sprint/);
});

test("a No match must not pitch any offer", () => {
  const pitch = get(checkEmail({ ...good, icpMatch: "No" }, brand), "no_pitch");
  assert.equal(pitch.pass, false);
  const friendly = get(checkEmail({ ...good, icpMatch: "No", body: "Hey Lena - great meeting you.\n\nHappy to stay in touch?" }, brand), "no_pitch");
  assert.equal(friendly.pass, true);
});

test("countWords ignores lone dashes and punctuation", () => {
  assert.equal(countWords("Hey Priya - good to meet you."), 6);
  assert.equal(countWords("2-week sprint -- done."), 3);
  assert.equal(countWords(""), 0);
});

test("normalizeUrl treats http/https, www and trailing slashes as the same page", () => {
  assert.equal(normalizeUrl("https://www.animalz.co/blog/"), normalizeUrl("http://animalz.co/blog"));
  assert.notEqual(normalizeUrl("https://animalz.co/blog"), normalizeUrl("https://animalz.co/about"));
});

test("checkSources passes only links that came from the run's searches", () => {
  const searched = new Set(["https://www.siegemedia.com/research/google-ai-ctr"]);
  assert.equal(checkSources([{ finding: "x", url: "https://siegemedia.com/research/google-ai-ctr/" }], searched).pass, true);
  const bad = checkSources([{ finding: "y", url: "https://made-up.example/news" }], searched);
  assert.equal(bad.pass, false);
  assert.match(bad.detail, /made-up\.example/);
  assert.equal(checkSources([], searched).pass, true, "no claims is fine");
});
