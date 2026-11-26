import { useEffect, useMemo, useState } from 'react';
import { api } from '../../api';
import './teg.css';
const FREQ = { M: ['Mensuelle', 12], T: ['Trimestrielle', 4], Q: ['Quadrimestrielle', 3], S: ['Semestrielle', 2], A: ['Annuelle', 1] };
const nf = d => new Intl.NumberFormat('fr-FR', { minimumFractionDigits: d, maximumFractionDigits: d });
const DT = v => nf(3).format(v || 0), nf0 = nf(0), nf2 = nf(2);
const pct = (v, d = 2) => v != null && isFinite(v) ? nf(d).format(v * 100) + ' %' : '—';
const fmtD = s => s ? `${s.slice(8, 10)}/${s.slice(5, 7)}/${s.slice(0, 4)}` : '—';
const today = new Date().toISOString().slice(0, 10);
const errMsg = d => typeof d === 'string' ? d : "Renseignez un montant et un nombre d'échéances valides.";

// Le taux nominal annuel est une règle métier (côté backend) : il n'est pas demandé à l'utilisateur.
const INIT = { sec: '', prod: '', D: 3000, freq: 'M', ltype: 'amort', n: 15, grace: 0, graceType: 'cap', insMode: 'int', disbDate: today, firstDate: '' };

function Field({ label, hint, children }) {
  return <label className="f">{label}{children}{hint && <span className="h">{hint}</span>}</label>;
}

export default function App({ user }) {
  const canManageRules = user?.role === 'super_admin';
  const [s, setS] = useState(INIT), [ref, setRef] = useState({ period: null, rows: [] });
  const [res, setRes] = useState(null), [err, setErr] = useState(''), [rev, setRev] = useState(0);
  const set = (k, v) => setS(o => ({ ...o, [k]: v }));

  useEffect(() => {
  api.tegProducts()
    .then(setRef)
    .catch(() => setErr("API injoignable : lancez le serveur FastAPI."));
}, []);

  // Simulation à chaque modification (250 ms après la dernière frappe)
  useEffect(() => {
  const t = setTimeout(async () => {
    try {
      const j = await api.tegSimulate({
        ...s,
        D: +s.D,
        n: Math.round(+s.n),
        grace: Math.round(+s.grace || 0),
        firstDate: s.firstDate || null,
        firstDatePrinted: true, // la date saisie est celle imprimée par T24 : le report dimanche → lundi est retrouvé automatiquement
      });

      setRes(j);
      setErr('');
    } catch (error) {
      setRes(null);
      setErr(
        error?.message ||
        "API injoignable : lancez le serveur FastAPI."
      );
    }
  }, 250);

  return () => clearTimeout(t);
}, [s, rev]);

  // sec = valeur métier du secteur ACM (conservée pour les correspondances produits),
  // secLabel = libellé affiché (« ACV » au lieu du libellé complet).
  const secLabel = useMemo(() => {
    const m = new Map();
    ref.rows.forEach(r => { if (r.sec && !m.has(r.sec)) m.set(r.sec, r.secLabel || r.sec); });
    return m;
  }, [ref]);
  const sectors = useMemo(() => [...new Set(ref.rows.map(r => r.sec))].sort((a, b) => a.localeCompare(b, 'fr')), [ref]);
  const prods = ref.rows.filter(r => !s.sec || r.sec === s.sec);
  const setSec = v => setS(o => ({ ...o, sec: v, prod: v && o.prod && ref.rows.find(r => r.name === o.prod)?.sec !== v ? '' : o.prod }));
  const ltHint = { flex: 'Intérêts seuls chaque mois ; capital remboursé à mi-durée (échéance n ÷ 2) et à la dernière échéance', infine: "Intérêts seuls à chaque échéance ; tout le capital à la dernière. Une seule échéance : n = 1, périodicité de la durée", amort: 'Échéance constante (capital + intérêts)' }[s.ltype];
  const gtHint = { int: 'Seuls les intérêts sont payés pendant la franchise', prin: 'Seul le principal est payé ; intérêts reportés et étalés ensuite', cap: " " }[s.graceType];

  return (
    <div className="teg-root">
    <div className="page">
     
      <div className="grid2">
        <section className="card">
          <div className="card-h"><h2>Conditions du crédit</h2><p>Montants en dinars, au millime · TEG selon la note ACM n°40</p></div>
          <div className="fg">
            <Field label="Secteur ACM">
              <select value={s.sec} onChange={e => setSec(e.target.value)}><option value="">Tous les secteurs</option>{sectors.map(x => <option key={x} value={x}>{secLabel.get(x) || x}</option>)}</select>
            </Field>
            <Field label="Produit" hint={ref.rows.length ? '' : 'Référentiel produits absent (backend/data/products.json)'}>
              <select value={s.prod} onChange={e => set('prod', e.target.value)}><option value="">— Choisir un produit —</option>
                {['AGR', 'ACV'].map(fm => <optgroup key={fm} label={fm === 'AGR' ? 'AGR · fonds de roulement / investissement' : 'ACV · amélioration des conditions de vie'}>
                  {prods.filter(r => r.fam === fm).map(r => <option key={r.name} value={r.name}>{r.name} · {r.secLabel || r.sec}</option>)}
                  {!prods.some(r => r.fam === fm) && <option disabled>Aucun produit</option>}</optgroup>)}
              </select>
            </Field>
            <Field label="Montant du microfinancement D (DT)"><input type="number" min="0" step="50" value={s.D} onChange={e => set('D', e.target.value)} /></Field>
            <Field label="Périodicité"><select value={s.freq} onChange={e => set('freq', e.target.value)}>{Object.entries(FREQ).map(([k, [l, n]]) => <option key={k} value={k}>{l} (N = {n})</option>)}</select></Field>
            <Field label="Type de crédit" hint={ltHint}><select value={s.ltype} onChange={e => set('ltype', e.target.value)}><option value="amort">Échéances constantes</option><option value="flex">Flexible (capital en 2 fois)</option><option value="infine">In fine (capital à la dernière échéance)</option></select></Field>
            <Field label="Nombre d'échéances n" hint="Franchise incluse"><input type="number" min="1" step="1" value={s.n} onChange={e => set('n', e.target.value)} /></Field>
            <Field label="Franchise (périodes)"><input type="number" min="0" step="1" value={s.grace} onChange={e => set('grace', e.target.value)} /></Field>
            <Field label="Type de franchise" hint={gtHint}><select value={s.graceType} onChange={e => set('graceType', e.target.value)}><option value="cap">Franchise capital et intérêt</option><option value="int">Franchise capital</option><option value="prin">Franchise intérêt</option></select></Field>
            <fieldset className="f radio"><legend>Assurance</legend><div className="row">
              {[['int', 'Assurance interne'], ['ext', 'Assurance externe']].map(([v, l]) => <label key={v}><input type="radio" name="insMode" value={v} checked={s.insMode === v} onChange={() => set('insMode', v)} />{l}</label>)}
            </div></fieldset>
            <Field label="Date de déblocage"><input type="date" value={s.disbDate} onChange={e => set('disbDate', e.target.value)} /></Field>
            <Field label="1re échéance (facultatif)" hint="Si elle tombe plus d'une période après le déblocage"><input type="date" value={s.firstDate} onChange={e => set('firstDate', e.target.value)} /></Field>
          </div>
          <p className="small muted">Inclus dans le TEG : intérêts, commission, assurance et assurance IRD exigées à l'octroi. Exclus : impôts et droits perçus pour le compte de l'État, frais et pénalités dus en cas d'inexécution du contrat (note ACM n°40, §II).</p>
        </section>
        <section className="card card-res">{err ? <div className="banner crit">{err}</div> : res ? <Result res={res} period={ref.period} /> : <div className="empty">Calcul…</div>}</section>
      </div>
      {res && !err && <Schedule res={res} />}
      {canManageRules && <Rules onSaved={() => setRev(x => x + 1)} />}
      <footer>Made by MHBA</footer>
    </div>
    </div>
  );
}

function Result({ res, period }) {
  const { result: r, params: p, product: pr, tegT24 } = res;
  const over = pr?.teag && r.teg != null && r.teg > pr.teag + 1e-9, mg = pr?.teag && r.teg != null ? (pr.teag - r.teg) * 100 : null;
  const pts = v => `${nf2.format(v)} point${v >= 2 ? 's' : ''}`;
  return <>
    <div className="card-h"><h2>Taux annuel effectif global</h2><p>Note ACM n°40{pr ? ` · ${pr.name}` : ''}</p></div>
    <div className={`big ${over ? 't-crit' : pr?.teag ? 't-ok' : ''}`}>{pct(r.teg)}</div>
    {pr ? <>
      <div className={`banner ${over ? 'crit' : mg != null && mg < 0.5 ? 'warn' : 'ok'}`}>
        {pr.teag ? (over ? <><b>TEG supérieur au TEAG excessif</b> du produit ({pct(pr.teag)}) de {pts(-mg)} : taux excessif, à réduire.</> : <>TEG inférieur au TEAG excessif du produit ({pct(pr.teag)}) : marge de {pts(mg)}{mg < 0.5 ? ', proche du seuil' : ''}.</>) : 'TEAG excessif non renseigné pour ce produit.'} Secteur ACM : {pr.secLabel || pr.sec} · famille {pr.fam}{period ? ` · référentiel ${period}` : ''}.
      </div>
      {p.D > pr.cap && <div className="banner crit"><b>Montant au-dessus du plafond</b> : un microcrédit ne peut pas dépasser {nf0.format(pr.cap)} DT.</div>}
    </> : <p className="small muted">Choisissez un produit pour vérifier le TEAG excessif et le plafond du crédit.</p>}
    {/*<p className="small muted">TEG = (1 + t)<sup>N</sup> − 1 avec t = {pct(r.t, 3)} par période et N = {r.N} · TEG affiché par T24 (actuariel, dates réelles, base 365) : <b>{pct(tegT24, 2)}</b></p>*/}
    <dl className="kv">
      <dt>Taux nominal annuel (règle métier)</dt><dd>{pct(p.rate, 2)}</dd>
      <dt>Taux de période du tableau</dt><dd>{pct(r.i, 3)}</dd>
      {r.flex ? <><dt>1re part du capital (échéance {r.b})</dt><dd>{DT(r.P1)} DT</dd><dt>Grosses échéances {r.b} · {r.n}</dt><dd>{DT(r.rows.find(x => x.k === r.b)?.pay)} · {DT(r.a)} DT</dd></>
        : r.infine ? <>{r.n - r.g > 1 && <><dt>Échéance d'intérêts</dt><dd>{DT(r.rows.find(x => x.k > r.g && x.k < r.n)?.pay)} DT</dd></>}<dt>Dernière échéance (capital + intérêts)</dt><dd>{DT(r.a)} DT</dd></>
        : <><dt>Échéance constante</dt><dd>{DT(r.a)} DT</dd></>}
      <dt>Commission C</dt><dd>{DT(p.fees)} DT</dd>
      <dt>Assurance · IRD</dt><dd>{DT(p.insPct)} DT · {DT(p.ird)} DT</dd>
      <dt>Net versé (D − C − assurances)</dt><dd>{DT(r.net)} DT</dd>
      {r.T > 0 && <><dt>Intérêts intercalaires (NJ = {r.NJ} j)</dt><dd>{DT(r.I)} DT</dd></>}
      <dt>Total des échéances</dt><dd>{DT(r.totalPaid)} DT</dd>
      <dt>Coût total du crédit</dt><dd>{DT(r.cost)} DT</dd>
    </dl>
    {/*<div className="eq">{DT(p.D)} − {DT(p.fees)} − {DT(p.ins)}{r.T === 1 && !r.extra ? ' − ' + DT(r.I) : ''} = Σ R<sub>p</sub> / (1 + t)<sup>p</sup>, p = 1 … {r.flows.length - 1}</div>*/}
    {r.NJ > 0 && <p className="small muted">1re échéance à plus d'une période du déblocage : NJ = {r.NJ} jours au taux quotidien iq = i ÷ 360. {r.extra ? 'NJ ≥ 15 : une période est ajoutée au calcul.' : 'NJ < 15 : pas de période ajoutée.'}</p>}
  </>;
}

function Schedule({ res }) {
  const { result: r, params: p } = res, n = r.rows.filter(x => x.k > 0).length;
  const fl = (x, j) => r.T === 1 ? (r.extra ? r.flows[j + 1] : (x.k === 0 ? null : r.flows[j])) : r.flows[j + 1 + (r.extra ? 1 : 0)];
  return <section className="card">
    <div className="card-h"><h2>Tableau d'amortissement</h2><p>{FREQ[p.freq][0]} · {n} échéances{r.g ? ` dont ${r.g} de franchise` : ''}</p></div>
    <div className="tw table-scroll"><table><thead><tr><th>N°</th><th>Date</th><th className="num">Capital début</th><th className="num">Échéance</th><th className="num">Intérêts</th><th className="num">Principal</th><th className="num">Capital fin</th><th className="num">Flux TEG</th></tr></thead><tbody>
      <tr><td>0</td><td>{fmtD(p.disbDate)}</td><td colSpan="5" className="small muted">Déblocage : {DT(p.D)} − commission {DT(p.fees)} − assurance {DT(p.insPct)} − IRD {DT(p.ird)}{r.T === 1 && !r.extra ? ' − intercalaires ' + DT(r.I) : ''}</td><td className="num">{DT(r.flows[0])}</td></tr>
      {r.extra && r.T !== 1 && <tr><td>·</td><td colSpan="6" className="small muted">Période théorique ajoutée (échéance nulle)</td><td className="num">{DT(0)}</td></tr>}
      {r.rows.map((x, j) => { const v = fl(x, j); return <tr key={j}><td>{x.k === 0 ? 'a0' : x.k}</td><td>{fmtD(x.date)}{x.label && <div className="small muted">{x.label}</div>}</td><td className="num">{DT(x.cap0)}</td><td className="num"><b>{DT(x.pay)}</b></td><td className="num">{DT(x.int)}</td><td className="num">{DT(x.prin)}</td><td className="num">{DT(x.cap1)}</td><td className="num">{v == null ? <span className="muted">déduit en 0</span> : DT(v)}</td></tr>; })}
      <tr className="tot"><td></td><td>Total</td><td></td><td className="num">{DT(r.totalPaid)}</td><td className="num">{DT(r.totalInt)}</td><td></td><td></td><td></td></tr>
    </tbody></table></div>
  </section>;
}

function Rules({ onSaved }) {
  const [r, setR] = useState(null), [msg, setMsg] = useState(''), [busy, setBusy] = useState(false);
  useEffect(() => {
    api.tegRules()
      .then(setR)
      .catch(() => {});
  }, []);
  if (!r) return null;
  const save = async () => {
    setBusy(true);
    try {
      const payload = Object.fromEntries(
        Object.entries(r).map(([k, v]) => [k, +v])
      );
      const j = await api.tegSaveRules(payload);
      setMsg('Règles enregistrées.');
      setR(j);
      onSaved();
    } catch (error) {
      setMsg(error?.message || errMsg(error?.detail));
    } finally {
      setBusy(false);
    }
  };
  const inp = (k, l, step, h) => <Field label={l} hint={h}><input type="number" min="0" step={step} value={r[k]} onChange={e => setR({ ...r, [k]: e.target.value })} /></Field>;
  return <details className="card"><summary><h2>Règles métier</h2></summary>
    <div className="fg">
      {inp('nominalRate', 'Taux nominal annuel (%)', '0.01', "Appliqué à toutes les simulations · taux de période = taux nominal ÷ N")}
      {inp('feeRate', "Commission · frais d'étude (% du montant)", '0.01', "Forcée à 0 DT pour le secteur ACV")}
      {inp('insRate', 'Assurance interne (% du montant)', '0.01', 'Assurance externe : 0')}
      {inp('ird', 'Assurance IRD interne (DT)', '0.001', 'Assurance externe : 0')}
      {inp('acvCap', "Plafond d'un crédit ACV (DT)", '1', 'Au-delà, la simulation est bloquée')}
    </div>
    <div className="row"><button onClick={save} disabled={busy}>{busy ? 'Enregistrement…' : 'Enregistrer'}</button>{msg && <span className="small">{msg}</span>}</div>
  </details>;
}
