import Link from "next/link";
import DemoClip from "@/components/DemoClip";
import { getLanding, getUser } from "@/lib/session";
import "@/app/landing.css";

const STEPS = [
  ["Colle un lien", "YouTube, rediff Twitch, ou importe ton fichier."],
  ["L'IA découpe", "Elle choisit les meilleurs moments, cadre l'orateur et anime les sous-titres."],
  ["Retouche et poste", "Ajuste dans l'éditeur si tu veux, télécharge, publie."],
];
const FEATURES = [
  ["Cadrage sur l'orateur", "Le visage reste au centre du 9:16, le B-roll est montré en entier."],
  ["Sous-titres animés", "Mot à mot, accroche en cascade, styles prêts à l'emploi."],
  ["Éditeur avec timeline", "Bornes, cadrage, police, musique, B-roll : tout se modifie à la main."],
  ["Règles de campagne", "Durée, format, mentions obligatoires respectés automatiquement.", "bientôt"],
];

export default async function Home() {
  const [landing, user] = await Promise.all([getLanding(), getUser().catch(() => null)]);
  const name = landing.product_name;
  return (
    <div className="lp">
      <header className="lp-bar">
        <span className="lp-logo">{name}</span>
        {user ? <Link href="/app">Mes clips</Link> : <Link href="/connexion">Connexion</Link>}
      </header>

      <section className="lp-hero">
        <h1>Tes vidéos longues → des clips prêts à poster, <em>en quasi illimité</em>.</h1>
        <p>TikTok, Shorts, Reels : {name} trouve les meilleurs moments, cadre, sous-titre et te laisse retoucher.</p>
        <div className="lp-cta">
          {user ? <Link className="lp-btn primary" href="/app">Ouvrir mes clips</Link>
                : <Link className="lp-btn primary" href="/inscription">Créer un compte</Link>}
          {landing.demo.length > 0 && <a className="lp-btn" href="#demo">Voir la démo</a>}
        </div>
      </section>

      {landing.demo.length > 0 && (
        <section id="demo" className="lp-demo">
          {landing.demo.slice(0, 3).map((c) => <DemoClip key={c.id} id={c.id} title={c.title} />)}
        </section>
      )}

      <section className="lp-section">
        <h2>Comment ça marche</h2>
        <ol className="lp-steps">
          {STEPS.map(([t, d], i) => <li key={t}><span>{i + 1}</span><h3>{t}</h3><p>{d}</p></li>)}
        </ol>
      </section>

      <section className="lp-section">
        <h2>Ce qui change tout</h2>
        <div className="lp-features">
          {FEATURES.map(([t, d, soon]) => (
            <div key={t} className="lp-feature"><h3>{t}{soon && <small>{soon}</small>}</h3><p>{d}</p></div>
          ))}
        </div>
      </section>

      <section className="lp-section">
        <h2>Tarifs <small>bêta</small></h2>
        <p className="lp-note">1 crédit = 1 minute de vidéo source. Les retouches dans l&apos;éditeur sont gratuites.</p>
        <div className="lp-plans">
          {landing.plans.map((p) => (
            <div key={p.name} className="lp-plan">
              <h3>{p.name}</h3>
              <p className="lp-price">{p.price_eur} €<span>/mois</span></p>
              <p>{p.credits} crédits</p>
              <Link className="lp-btn" href="/inscription">Commencer</Link>
            </div>
          ))}
        </div>
      </section>

      <footer className="lp-footer">{name} · {new Date().getFullYear()}</footer>
    </div>
  );
}
