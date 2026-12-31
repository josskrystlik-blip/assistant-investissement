// Illustration de R-01, R-05 et R-11. Les vraies règles vivent dans `risk/domain/rules.py`.
// Tout est compté en entiers : centimes, et dix-millièmes de pour cent.
const ORDER = { toPay: 10300n, cash: 40000n, limitPrice: 5100n, lastPrice: 5000n };

function parse(text, decimals) {
  const match = /^(\d{1,9})(?:[.,](\d+))?$/.exec(text.trim());
  if (!match || (match[2] ?? "").length > decimals) return null;
  return BigInt(match[1] + (match[2] ?? "").padEnd(decimals, "0"));
}

const gap = ORDER.limitPrice - ORDER.lastPrice;
const RULES = [
  { id: "amount", decimals: 2, check: (limit) => ORDER.toPay <= limit, measured: "103,00 € à payer" },
  { id: "cash", decimals: 2, check: (limit) => limit <= ORDER.cash - ORDER.toPay, measured: "297,00 € restants" },
  { id: "gap", decimals: 4, check: (limit) => gap * 1000000n <= limit * ORDER.lastPrice, measured: "2 % d'écart" },
];

function judge({ id, decimals, check, measured }) {
  const text = document.getElementById(id).value;
  const limit = parse(text, decimals);
  if (!text.trim()) return { ok: false, missing: true, message: "Limite non réglée" };
  if (limit === null) return { ok: false, missing: true, message: `Écrivez un nombre positif, avec ${decimals} décimales au plus` };
  const ok = check(limit);
  return { ok, missing: false, message: `${ok ? "Respectée" : "Dépassée"} : ${measured}` };
}

function update() {
  const results = RULES.map((rule) => {
    const result = judge(rule);
    const output = document.getElementById(`${rule.id}-result`);
    output.textContent = result.message;
    output.classList.toggle("ok", result.ok);
    return result;
  });
  const accepted = results.every((result) => result.ok);
  const verdict = document.getElementById("verdict");
  verdict.textContent = accepted ? "En attente d'approbation" : "Refusée";
  verdict.classList.toggle("ok", accepted);
  document.getElementById("verdict-note").textContent = accepted
    ? "Ces trois règles sont respectées. L'outil s'arrête là : la décision vous revient."
    : results.some((result) => result.missing)
      ? "Une limite absente fait refuser la proposition. L'outil ne suggère aucune valeur."
      : "Une seule règle en échec suffit à refuser.";
}

const form = document.getElementById("demo");
form.addEventListener("input", update);
form.addEventListener("submit", (event) => event.preventDefault());
update();
