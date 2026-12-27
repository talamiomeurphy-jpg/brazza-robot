import React from 'react';
import {registerRoot, Composition, Audio, getInputProps, AbsoluteFill, Sequence, Img, staticFile, useCurrentFrame, spring, interpolate} from 'remotion';

const F = 30, VERT = '#104B2D', OR = '#F29900', JAUNE = '#FFCD28';
const P = getInputProps();
const SCENES = P.scenes || [], FIN = 105;
const TOTAL = SCENES.reduce((t, s) => t + s.duree, 0) + FIN;
const ressort = (f, retard = 0) => spring({frame: f - retard, fps: F, config: {damping: 12, stiffness: 140}});

const Mots = ({texte, duree}) => {
  const f = useCurrentFrame();
  const mots = texte.split(' ');
  const groupes = [];
  for (let i = 0; i < mots.length; i += 4) groupes.push(mots.slice(i, i + 4));
  const poids = (g) => g.join(' ').length;
  let debut = 0, g = 0;
  while (g < groupes.length - 1 && f >= debut + duree * poids(groupes[g]) / texte.length) {
    debut += duree * poids(groupes[g]) / texte.length; g++;
  }
  const fort = [...groupes[g]].sort((a, b) => b.length - a.length)[0];
  return <div style={{position: 'absolute', left: 70, right: 70, top: 1150, display: 'flex', flexWrap: 'wrap', justifyContent: 'center', gap: 18}}>
    {groupes[g].map((m, i) => {
      const s = ressort(f, debut + i * 4);
      return <span key={g + '-' + i} style={{fontSize: 86, fontWeight: 900, padding: '6px 22px', borderRadius: 22,
        color: m === fort ? VERT : 'white', background: m === fort ? JAUNE : 'rgba(10,40,25,.86)',
        opacity: Math.min(1, s), transform: `translateY(${(1 - s) * 90}px) scale(${0.6 + 0.4 * s}) rotate(${(1 - s) * -8}deg)`}}>{m}</span>;
    })}
  </div>;
};

const Scene = ({image, texte, n, duree, titre}) => {
  const f = useCurrentFrame();
  const rond = interpolate(ressort(f), [0, 1], [0, 150]);
  const zoom = interpolate(f, [0, duree + 20], n % 2 ? [1.22, 1.06] : [1.06, 1.22]);
  return <AbsoluteFill style={{clipPath: n ? `circle(${rond}% at ${n % 2 ? '100% 0%' : '0% 100%'})` : undefined}}>
    <Img src={staticFile(image)} style={{width: '100%', height: '100%', objectFit: image.startsWith('photo_') ? 'cover' : 'contain', transform: `scale(${image.startsWith('photo_') ? zoom : 0.85})`}} />
    <AbsoluteFill style={{background: 'linear-gradient(transparent 45%, rgba(0,0,0,.65))'}} />
    <div style={{position: 'absolute', left: 0, top: 1090, height: 14, width: ressort(f, 6) * 620, background: OR}} />
    <Mots texte={texte} duree={duree} />
    {titre ? <div style={{position: 'absolute', left: 50, right: 270, top: 100, fontSize: 56, fontWeight: 900, color: 'white', background: OR, borderRadius: 26, padding: '16px 30px', transform: `translateX(${(ressort(f, 4) - 1) * 1100}px)`}}>{titre}</div> : null}
  </AbsoluteFill>;
};

const Fin = () => {
  const f = useCurrentFrame();
  return <AbsoluteFill style={{background: `radial-gradient(circle at 50% 35%, #1D7A4A, ${VERT} 70%)`, alignItems: 'center', clipPath: `circle(${ressort(f) * 150}% at 50% 50%)`}}>
    {[0, 1, 2].map((i) => {
      const p = ((f + i * 20) % 60) / 60;
      return <div key={i} style={{position: 'absolute', top: 600 - 300, width: 600, height: 600, borderRadius: '50%', border: `6px solid ${JAUNE}`, opacity: 1 - p, transform: `scale(${0.8 + p})`}} />;
    })}
    <div style={{position: 'absolute', top: 370, width: 460, height: 460, borderRadius: '50%', background: 'white', display: 'flex', alignItems: 'center', justifyContent: 'center', transform: `scale(${ressort(f, 6)}) rotate(${(1 - ressort(f, 6)) * 180}deg)`}}>
      <Img src={staticFile('logo.png')} style={{width: 380, height: 380, objectFit: 'contain'}} />
    </div>
    <div style={{position: 'absolute', top: 990, padding: '0 80px', textAlign: 'center', fontSize: 82, fontWeight: 900, color: 'white', transform: `translateY(${(1 - ressort(f, 20)) * 900}px)`}}>Inscris ton commerce</div>
    <div style={{position: 'absolute', top: 1260, padding: '26px 60px', borderRadius: 80, background: OR, fontSize: 70, fontWeight: 900, color: 'white', transform: `scale(${ressort(f, 34) * (1 + 0.03 * Math.sin(f / 5))})`}}>brazza-market.cg</div>
  </AbsoluteFill>;
};

const Video = () => {
  const f = useCurrentFrame();
  return <AbsoluteFill style={{background: VERT, fontFamily: 'DejaVu Sans, sans-serif'}}>
    <Audio src={staticFile('voix.wav')} />
    {P.musique ? <Audio src={staticFile('musique.mp3')} volume={0.08} loop /> : null}
    {SCENES.map((s, n) => {
      const from = SCENES.slice(0, n).reduce((t, x) => t + x.duree, 0);
      return <Sequence key={n} from={from} durationInFrames={s.duree + 20}><Scene image={s.media} texte={s.phrase} duree={s.duree} titre={n === 0 ? P.titre : ''} n={n} /></Sequence>;
    })}
    <Sequence from={TOTAL - FIN}><Fin /></Sequence>
    <div style={{position: 'absolute', right: 40, top: 90, width: 200, height: 200, borderRadius: '50%', background: 'white', display: 'flex', alignItems: 'center', justifyContent: 'center', transform: `scale(${ressort(f)})`, boxShadow: '0 10px 40px rgba(0,0,0,.35)'}}>
      <Img src={staticFile('logo.png')} style={{width: 170, height: 170, objectFit: 'contain'}} />
    </div>
    <div style={{position: 'absolute', left: 0, bottom: 0, height: 16, width: `${(f / TOTAL) * 100}%`, background: OR}} />
  </AbsoluteFill>;
};

registerRoot(() => <Composition id="exemple" component={Video} durationInFrames={TOTAL} fps={F} width={1080} height={1920} />);