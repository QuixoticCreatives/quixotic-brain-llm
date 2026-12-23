import { useEffect, useRef, useState } from 'react';
import { api, session } from '../api';
import { Icon } from '../icons';
import { GuideCard, openClientPicker } from '../components/ClientGuide';
import { Mascot } from '../components/Mascot';
import { go, replaceRoute, useApp, useRoute } from '../state';
import { Banner, can, copyWithToast, Loading, openDrawer, openModal, toast, useAction } from '../ui';
import type { ClientGuide, ClientRef, Msg, Source } from '../types';

/* PRD §4.1 home screen + §6 chat. Suggestion cards submit example questions; they are never hard-coded answers (FR-CHAT-03). */
const SUGGESTIONS: [string, string, string][] = [
  ['msg', 'Customer says too expensive', 'A customer says the price is too expensive. How should I respond?'],
  ['doc', 'Booking script', 'What is the booking script?'],
  ['shield', 'Refund policy', 'What is our refund policy?'],
  ['users', 'Lead qualification', 'How do I qualify a lead?'],
];
/* Floating labels around the mascot; clicking one starts a question. Positions measured from the screenshots (px from centre). */
const BUBBLES = [
  { label: 'Scripts', icon: 'doc', side: 'l', x: -268, y: 36, fill: 'Show me the script for ' },
  { label: 'Policies', icon: 'shield', side: 'l', x: -229, y: 118, fill: 'What is our policy on ' },
  { label: 'Objections', icon: 'msg', side: 'r', x: 132, y: 30, fill: 'How do I handle this objection: ' },
  { label: 'SOPs', icon: 'doc', side: 'r', x: 133, y: 110, fill: 'What is the SOP for ' },
];
const MODES = [['general', 'Answer', 'Ask anything within your departments'], ['search', 'Search only', 'Show matching knowledge without writing an answer']];
// Owner-approved addition 2026-10-20 (docs/PRD_GAPS.md §0): shown only to upsellers and fresh sellers; the server checks again.
/* Owner 2026-10-24: images. Pasted / dropped / attached pictures are shrunk in the browser (max 2048 px, JPEG) so a phone
   screenshot or photo uploads fast; the server accepts up to 4 images of 8 MB. Nothing is stored. */
const MAX_IMAGES = 4;
function shrinkImage(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onerror = () => reject(new Error('Could not read the image'));
    reader.onload = () => {
      const img = new Image();
      img.onerror = () => reject(new Error('That file is not an image we can read'));
      img.onload = () => {
        const scale = Math.min(1, 2048 / Math.max(img.width, img.height));
        const c = document.createElement('canvas');
        c.width = Math.round(img.width * scale); c.height = Math.round(img.height * scale);
        const g = c.getContext('2d')!; g.fillStyle = '#fff'; g.fillRect(0, 0, c.width, c.height); g.drawImage(img, 0, 0, c.width, c.height);
        resolve(c.toDataURL('image/jpeg', 0.88));
      };
      img.src = String(reader.result);
    };
    reader.readAsDataURL(file);
  });
}


const TRANSLATE_MODE = ['translate', 'Translate', 'Any language → any language you type, ready to send'];
// QA 2026-10-24 (QAI-01): same list as the server (backend/api/v1/translate.py TARGET_LANGUAGES)
// V2 2026-10-26: the default detects the direction per message (English -> Roman Urdu, Roman Urdu -> English)
const AUTO_TARGET = 'English ↔ Roman Urdu';
const TARGETS = [AUTO_TARGET, 'English', 'Roman Urdu', 'Urdu', 'Spanish', 'German', 'French', 'Arabic', 'Portuguese', 'Italian', 'Turkish', 'Hindi', 'Chinese',
  'Japanese', 'Korean', 'Russian', 'Punjabi', 'Persian', 'Indonesian'];
const CONF: Record<string, [string, string]> = { high: ['High confidence', 'green'], medium: ['Medium confidence', 'amber'], low: ['Low confidence', 'red'], general: ['General AI answer', ''], web: ['Web search answer', ''] };
const REASONS = ['Wrong answer', 'Not what I asked', 'Too long', 'Too short', 'Missing information'];

function fromStored(c: any): Msg {
  if (c.kind === 'search') return { role: 'ai', kind: 'search', question: c.question, results: c.results || [] };
  return { role: 'ai', kind: 'ask', question: c.question, query_id: c.query_id, answer: c.answer, confidence: c.confidence, sources: c.sources || [], found: !c.actions, gap_id: c.gap_id };
}

export function Ask({ resetKey }: { resetKey: number }) {
  const app = useApp(); const route = useRoute();
  const [thread, setThread] = useState<Msg[]>([]);
  const [convId, setConvId] = useState<string | null>(null);
  const [scope, setScope] = useState<string | null>(null);
  const [mode, setMode] = useState('general');
  const [target, setTarget] = useState(AUTO_TARGET);       // QAI-01 / V2: chosen translation language
  const [web, setWeb] = useState(false);
  const [files, setFiles] = useState<string[]>([]);              // owner 2026-10-24: pasted images for the next message
  // QA 2026-10-25: follow-ups keep seeing the chat's last image (pasted or created) for a few messages; never stored on the server
  const [earlier, setEarlier] = useState<{ images: string[]; left: number } | null>(null);
  const [client, setClient] = useState<ClientRef | null>(null);     // owner 2026-12-22: the client this chat is about
  const started = useRef<string | null>(null);                        // the chat started on this screen: already shown, so not loaded again
  const openChat = useRef(route.chat); openChat.current = route.chat;
  // Owner 2026-12-23: each chat is its own. `view` changes whenever another chat (or "New chat") is opened, so an answer that arrives
  // late is never shown in, or saved to, the chat that is open now; it stays in the chat where it was asked.
  const view = useRef(0);
  const [reload, setReload] = useState(0);
  const [busy, setBusy] = useState(false);
  const [loadingChat, setLoadingChat] = useState(false);
  const threadEnd = useRef<HTMLDivElement>(null);

  useEffect(() => { // open a saved chat, or start fresh on "New chat"
    setEarlier(null);
    if (route.chat && (route.chat === convId || route.chat === started.current)) { started.current = null; return; }
    const mine = ++view.current;
    started.current = null; setThread([]); setConvId(null); setClient(null); setBusy(false); setLoadingChat(!!route.chat);
    if (!route.chat) return;
    api(`/v1/chats/${route.chat}`).then(conv => {
      if (view.current !== mine) return;                 // another chat was opened while this one was loading
      setThread(conv.messages.map((m: any) => m.role === 'user' ? { role: 'user', text: m.content.text } : fromStored(m.content)));
      setConvId(conv.id); setMode('general');
      const dep = conv.department_id && app.departments.find(d => d.id === conv.department_id); setScope(dep ? dep.name : null);
      const about = [...conv.messages].reverse().find((m: any) => m.content.client_id)?.content.client_id;   // the chat keeps only the id; facts are read fresh
      if (about) api<ClientGuide>(`/v1/clients/${about}/guide`).then(g => { if (g.client && openChat.current === conv.id) { setClient(g.client); showGuide(g); } })
        .catch(() => {});                          // a client this person can no longer see: the chat still opens
    }).catch(e => { if (view.current !== mine) return; toast(e.status === 404 ? 'That chat no longer exists.' : e.message); go('ask'); })
      .finally(() => { if (view.current === mine) setLoadingChat(false); });
  }, [route.chat, resetKey, reload]); // eslint-disable-line react-hooks/exhaustive-deps

  /* The card under the newest answer always shows what is known now. */
  const showGuide = (g: ClientGuide) => setThread(t => t.map((m, k) => (k === t.length - 1 && 'kind' in m && m.kind === 'ask' ? { ...m, guide: g } : m)));
  const pickClient = (c: ClientRef) => { const mine = view.current; setClient(c); api<ClientGuide>(`/v1/clients/${c.id}/guide`).then(g => { if (view.current === mine) showGuide(g); }).catch(e => toast(e.message)); };

  useEffect(() => { threadEnd.current?.scrollIntoView({ block: 'end' }); }, [thread]);

  const submit = async (text: string, forceMode?: string) => {
    const imgs = forceMode ? [] : files;
    const q = text.trim() || (imgs.length ? 'Please look at the attached image and help me with it.' : '');
    if (!q || busy) return;
    const reuse = !imgs.length && !forceMode && earlier && earlier.left > 0 && mode !== 'translate' && mode !== 'search' ? earlier.images : [];
    const m2 = forceMode || mode;                    // owner 2026-11-14: image creation removed
    setBusy(true); setFiles([]);
    if (imgs.length) setEarlier({ images: imgs, left: 3 });
    else if (reuse.length) setEarlier(e => e && { ...e, left: e.left - 1 });
    const note = imgs.length || reuse.length ? 'Looking at the image…' : undefined;
    setThread(t => [...t, { role: 'user', text: text.trim(), images: imgs }, { role: 'ai', loading: true, note }]);
    const body = { question: q, department: scope || undefined, conversation_id: convId || undefined };
    let msg: Msg;
    const mine = view.current;
    try {
      if (m2 === 'translate') {                     // not saved to chat history: client messages stay private
        const r = await api('/v1/translate', { method: 'POST', body: { text: q, target } });
        msg = { role: 'ai', kind: 'translate', question: q, english: r.english, target: r.target, source: r.source };
      } else if (m2 === 'search') {
        const r = await api('/v1/search', { method: 'POST', body });
        msg = { role: 'ai', kind: 'search', question: q, results: r.results }; saved(r, mine);
      } else {
        const r = await api('/v1/ask', { method: 'POST', body: { ...body, client_id: client?.id, mode: 'general', web_search: web, images: imgs.length ? imgs : reuse, images_earlier: !imgs.length && reuse.length > 0 } });
        msg = { role: 'ai', kind: 'ask', question: q, query_id: r.query_id, answer: r.answer, confidence: r.confidence, sources: r.sources || [], web_sources: r.web_sources || [], found: !r.actions, gap_id: r.gap_id, guide: r.client_guide }; saved(r, mine);
      }
    } catch (e) { msg = { role: 'ai', error: (e as Error).message, question: q }; }
    if (view.current !== mine) return;                     // they are in another chat now
    setThread(t => [...t.slice(0, -1), msg]); setBusy(false);
  };
  const saved = (r: { conversation_id?: string }, mine: number) => {
    if (!r.conversation_id) return;
    if (view.current !== mine) {                           // answered after they moved on: only that chat, if open again, shows it
      if (openChat.current === r.conversation_id) { setConvId(null); setReload(n => n + 1); }
      app.reloadChats();
      return;
    }
    if (!convId) { setConvId(r.conversation_id); started.current = r.conversation_id; replaceRoute('chat/' + r.conversation_id); }
    app.reloadChats();
  };
  const update = (i: number, patch: Partial<Msg>) => setThread(t => t.map((m, k) => (k === i ? ({ ...m, ...patch } as Msg) : m)));
  const retry = (i: number, question: string) => { setThread(t => t.slice(0, i - 1)); setTimeout(() => submit(question)); };

  const composer = (compact: boolean) => (
    <Composer client={client} pickClient={pickClient} clearClient={() => setClient(null)} compact={compact} busy={busy} mode={mode} setMode={setMode} target={target} setTarget={setTarget} web={web} setWeb={setWeb} files={files} setFiles={setFiles} earlier={earlier} clearEarlier={() => setEarlier(null)} scope={scope} setScope={setScope} onSend={submit} />
  );

  if (loadingChat) return <Loading />;

  if (!thread.length) return (
    <div className="hero-glow relative flex-1 flex flex-col overflow-hidden">
      <Waves />
      <div className="relative z-[1] flex flex-col items-center w-full max-w-[1000px] mx-auto px-5 pt-[85px] pb-10 max-md:pt-16">
        <h1 className="relative text-center font-extrabold tracking-[-0.035em] leading-[1.1] text-[clamp(38px,6vw,58px)]">
          Ask <span className="text-orange">Quixotic AI</span>
          <svg className="absolute left-[calc(100%+10px)] -top-[22px] w-[38px] h-[38px] text-orange max-md:w-7 max-md:h-7 max-md:left-[calc(100%+4px)]" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinejoin="round" aria-hidden="true">
            <path d="M12 1.5l2.4 8.1 8.1 2.4-8.1 2.4L12 22.5l-2.4-8.1L1.5 12l8.1-2.4z" />
          </svg>
        </h1>
        <p className="text-ink-2 text-center max-w-[600px] mt-3.5 text-[clamp(15px,2vw,18px)] leading-[1.5]">
          Get instant answers from your call center knowledge base — scripts, objections, SOPs, policies and more.
        </p>
        {/* mascot stage: 216 px tall on desktop; on small screens the labels reflow under the mascot (PRD §4.4) */}
        <div className="relative w-full h-[216px] flex-none max-md:h-auto max-md:flex max-md:flex-col max-md:items-center max-md:py-4">
          <Mascot className="mascot md:absolute md:left-1/2 md:top-[21px] md:-ml-[77px]" width={155} />
          <div className="max-md:flex max-md:flex-wrap max-md:justify-center max-md:gap-2 max-md:mt-3">
            {BUBBLES.map(b => (
              <button key={b.label} className={`bubble ${b.side} max-md:!static max-md:after:hidden`} style={{ left: `calc(50% + ${b.x}px)`, top: b.y }}
                onClick={() => { const el = document.getElementById('q') as HTMLTextAreaElement | null; if (el) { el.value = b.fill; el.dispatchEvent(new Event('input', { bubbles: true })); el.focus(); } }}>
                <Icon name={b.icon} />{b.label}
              </button>
            ))}
          </div>
        </div>
        <div className="w-full max-w-[960px]">{composer(false)}</div>
        <div className="w-full max-w-[960px] mt-[26px]">
          <p className="text-muted text-sm mb-2.5">Try asking about...</p>
          <div className="grid grid-cols-4 gap-3 max-lg:grid-cols-2 max-sm:flex max-sm:overflow-x-auto max-sm:snap-x max-sm:pb-2">
            {SUGGESTIONS.map(s => (
              <button key={s[1]} className="tcard max-sm:min-w-[220px] max-sm:snap-start" onClick={() => submit(s[2])}>
                <span className="w-10 h-10 rounded-xl bg-orange-50 text-orange grid place-items-center flex-none"><Icon name={s[0]} size={20} /></span>
                <span>{s[1]}</span>
                <span className="ml-auto text-orange"><Icon name="chevr" size={18} /></span>
              </button>
            ))}
          </div>
        </div>
      </div>
    </div>
  );

  return (
    <div className="hero-glow relative flex-1 flex flex-col">
      <div className="relative z-[1] flex-1 flex flex-col max-w-[780px] w-full mx-auto px-5">
        <div className="flex-1 flex flex-col gap-[26px] pt-14 pb-6">
          {thread.map((m, i) => <Message key={i} m={m} i={i} last={i === thread.length - 1} pickClient={pickClient} showGuide={showGuide} update={update} retry={retry} submit={submit} />)}
          <div ref={threadEnd} className="scroll-mb-[230px]" />{/* the message box covers the bottom of the page */}
        </div>
        <div className="sticky bottom-0 pt-2 pb-5 bg-gradient-to-b from-transparent to-canvas to-30%">
          {composer(true)}
          <p className="text-center text-muted text-xs mt-2.5">Company facts come only from approved knowledge; other answers are general AI help.</p>
        </div>
      </div>
    </div>
  );
}

function Waves() {
  return (
    <svg className="waves absolute inset-x-0 top-10 h-[380px] w-full pointer-events-none opacity-55" viewBox="0 0 1000 380" preserveAspectRatio="none" aria-hidden="true">
      <path d="M0 120C180 40 300 200 500 120S820 40 1000 130" /><path d="M0 170C200 90 320 250 520 170S840 90 1000 180" /><path d="M0 230C220 150 340 310 540 230S860 150 1000 240" />
    </svg>
  );
}

/* PRD §4.1 composer: + · Web Search · Company Knowledge on the left; microphone · send on the right. */
function Composer({ client, pickClient, clearClient, compact, busy, mode, setMode, target, setTarget, web, setWeb, files, setFiles, earlier, clearEarlier, scope, setScope, onSend }: {
  client: ClientRef | null; pickClient: (c: ClientRef) => void; clearClient: () => void; compact: boolean; busy: boolean; mode: string; setMode: (m: string) => void; target: string; setTarget: (t: string) => void; web: boolean; setWeb: (w: boolean) => void; files: string[]; setFiles: (f: string[]) => void; earlier: { images: string[]; left: number } | null; clearEarlier: () => void; scope: string | null; setScope: (s: string | null) => void; onSend: (q: string) => void;
}) {
  const app = useApp();
  const [text, setText] = useState(''); const [pop, setPop] = useState<'mode' | 'scope' | null>(null);
  const ta = useRef<HTMLTextAreaElement>(null); const box = useRef<HTMLDivElement>(null);
  useEffect(() => { if (!compact) ta.current?.focus(); }, [compact]);
  useEffect(() => {
    const el = ta.current; if (!el) return;
    const sync = () => { setText(el.value); el.style.height = 'auto'; el.style.height = Math.min(el.scrollHeight, 200) + 'px'; };
    el.addEventListener('input', sync); return () => el.removeEventListener('input', sync);
  }, []);
  useEffect(() => {
    if (!pop) return;
    const close = (e: MouseEvent) => { if (!box.current?.contains(e.target as Node)) setPop(null); };
    const esc = (e: KeyboardEvent) => { if (e.key === 'Escape') setPop(null); };       // keyboard users can close the menu
    document.addEventListener('mousedown', close); document.addEventListener('keydown', esc);
    return () => { document.removeEventListener('mousedown', close); document.removeEventListener('keydown', esc); };
  }, [pop]);
  const send = () => { if ((!text.trim() && !files.length) || busy) return; onSend(text); setText(''); if (ta.current) { ta.current.value = ''; ta.current.style.height = 'auto'; } };
  const slang = app.me.preferences?.discord_slang === true;
  const [savingSlang, setSavingSlang] = useState(false);
  const toggleSlang = async () => {
    setSavingSlang(true);
    try {
      const prefs = await api('/v1/auth/preferences', { method: 'PUT', body: { ...app.me.preferences, discord_slang: !slang } });
      app.setMe({ ...app.me, preferences: prefs });
      toast(slang ? 'Slang Mode off: normal style' : 'Slang Mode on: short, casual Discord-style messages');
    } catch (e) { toast((e as Error).message); }
    setSavingSlang(false);
  };
  const [drag, setDrag] = useState(false);
  const addImages = async (list: File[]) => {
    const pics = list.filter(f => f.type.startsWith('image/'));
    if (!pics.length) return;
    const room = MAX_IMAGES - files.length;
    if (room <= 0) { toast(`Up to ${MAX_IMAGES} images per message`); return; }
    try {
      const urls = await Promise.all(pics.slice(0, room).map(shrinkImage));
      setFiles([...files, ...urls]);
      if (pics.length > room) toast(`Only ${MAX_IMAGES} images per message`);
    } catch (e) { toast((e as Error).message); }
  };
  const onPaste = (e: React.ClipboardEvent) => {
    const pics = Array.from(e.clipboardData.items).filter(i => i.kind === 'file' && i.type.startsWith('image/')).map(i => i.getAsFile()!).filter(Boolean);
    if (pics.length) { e.preventDefault(); addImages(pics); }
  };

  return (
    <div className={`relative z-[2] w-full bg-white rounded-3xl border px-4 pt-4 pb-3.5 ${drag ? 'border-orange ring-2 ring-orange/30' : 'border-line'} ${compact ? 'shadow-card' : 'shadow-lift'}`}
      onDragOver={e => { if (Array.from(e.dataTransfer.items).some(i => i.kind === 'file')) { e.preventDefault(); setDrag(true); } }}
      onDragLeave={() => setDrag(false)}
      onDrop={e => { e.preventDefault(); setDrag(false); addImages(Array.from(e.dataTransfer.files)); }}>
      {!files.length && earlier && earlier.left > 0 && mode !== 'translate' && (
        <div className="flex items-center gap-2 mb-2 text-[13px] text-muted" aria-label="Image from earlier in this chat">
          <img src={earlier.images[0]} alt="" className="h-9 w-9 object-cover rounded-lg border border-line opacity-80" />
          Follow-ups use the image{earlier.images.length > 1 ? 's' : ''} from earlier
          <button className="px-1.5 rounded-full hover:bg-canvas" aria-label="Stop using the earlier image" title="Stop using it" onClick={clearEarlier}>✕</button>
        </div>
      )}
      {files.length > 0 && (
        <div className="flex flex-wrap gap-2 mb-2" aria-label="Attached images">
          {files.map((u, k) => (
            <div key={k} className="relative">
              <img src={u} alt={`Attached image ${k + 1}`} className="h-16 w-16 object-cover rounded-xl border border-line" />
              {files.length > 1 && <span className="absolute bottom-0.5 left-0.5 px-1.5 rounded-md bg-ink/80 text-white text-[11px] font-bold">{k + 1}</span>}
              <button className="absolute -top-1.5 -right-1.5 h-5 w-5 rounded-full bg-ink text-white text-xs leading-5" aria-label={`Remove image ${k + 1}`}
                onClick={() => setFiles(files.filter((_, j) => j !== k))}>✕</button>
            </div>))}
        </div>
      )}
      {client && mode !== 'search' && mode !== 'translate' && (
        <div className="flex items-center gap-1.5 mb-1.5 px-2 text-[13px] text-ink-2"><Icon name="users" size={15} className="text-orange" />About <b className="max-w-[220px] truncate">{client.name}</b>
          <button className="px-1.5 rounded-full hover:bg-canvas" aria-label="Stop using this client" title="Not about this client" onClick={clearClient}>✕</button></div>)}
      <textarea id="q" ref={ta} rows={compact ? 1 : 2} aria-label="Your question"
        placeholder={mode === 'translate' ? (target === AUTO_TARGET ? 'Write English or Roman Urdu text to translate…' : `Write the text to translate into ${target}…`) : 'Ask anything about work, or paste an image (Ctrl+V)…'}
        className={`w-full border-0 outline-none resize-none bg-transparent px-2 py-1.5 text-base leading-normal placeholder:text-muted max-h-[200px] ${compact ? 'min-h-11' : 'min-h-14'}`}
        onPaste={onPaste}
        onKeyDown={e => { if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); send(); } }} />
      <div ref={box} className="relative flex flex-wrap items-center gap-2.5 mt-1.5">
        <button className="circle-btn" aria-label="Answer mode" title="Answer mode" aria-expanded={pop === 'mode'} onClick={() => setPop(pop === 'mode' ? null : 'mode')}><Icon name="plus" size={20} /></button>
        {/* Owner 2026-10-24: Discord Slang Mode as a quick toggle (saved per user, same setting as in Personalization) */}
        <button className={`pill max-sm:px-3 ${slang ? 'on' : ''}`} aria-pressed={slang} disabled={savingSlang}
          title={slang ? 'Slang Mode is ON: short, casual Discord-style messages. Click to turn off.' : 'Turn on Slang Mode: short, casual Discord-style messages'}
          onClick={toggleSlang}>
          <Icon name="msg" size={17} /><span className="max-sm:hidden">Slang Mode</span>
        </button>
        <button className={`pill max-sm:px-3 ${scope || web ? 'on' : ''}`} aria-haspopup="listbox" aria-expanded={pop === 'scope'} onClick={() => setPop(pop === 'scope' ? null : 'scope')}>
          <Icon name={web ? 'globe' : 'notes'} size={17} /><span className="max-sm:hidden max-w-[200px] truncate">{(scope || 'Company Knowledge') + (web ? ' + Web' : '')}</span><Icon name="chevd" size={15} />
        </button>
        {/* QAI-12: an X removes the selected mode at once (before, only a page refresh did) */}
        {mode === 'search' && <span className="chip orange gap-1">Search only
          <button className="ml-1 -mr-1 px-1 rounded-full hover:bg-white/60" aria-label="Cancel Search only" title="Cancel" onClick={() => setMode('general')}>✕</button></span>}
        {web && <span className="chip orange gap-1"><Icon name="globe" size={14} /> Web Search
          <button className="ml-1 -mr-1 px-1 rounded-full hover:bg-white/60" aria-label="Turn off Web Search" title="Turn off" onClick={() => { setWeb(false); toast('Web Search off: office answers only'); }}>✕</button></span>}
        {mode === 'translate' && <span className="chip orange gap-1">Translate to
          {/* owner 2026-10-24: any language - type it, or pick a suggestion */}
          <input className="bg-transparent font-semibold outline-none w-40 max-sm:w-24 border-b border-current/30" aria-label="Translate to" list="qb-languages"
            value={target} onChange={e => setTarget(e.target.value)} onFocus={e => e.target.select()} placeholder="Any language" />
          <datalist id="qb-languages">{TARGETS.map(t => <option key={t} value={t} />)}</datalist>
          <button className="ml-1 -mr-1 px-1 rounded-full hover:bg-white/60" aria-label="Cancel translation mode" title="Cancel" onClick={() => setMode('general')}>✕</button></span>}
        <span className="flex-1" />
        {/* PRD §6 FR-CHAT-02: voice questions are P1 (§14). */}
        <button className="circle-btn" aria-label="Voice input" title="Voice input" onClick={() => toast('Voice questions are coming in a later release.')}><Icon name="mic" size={19} /></button>
        <button className="send-btn" aria-label="Send" disabled={(!text.trim() && !files.length) || busy} onClick={send}><Icon name="send" size={20} /></button>

        {pop === 'mode' && (
          <div className="pop">
            <div className="ph">Mode</div>
            {(app.me.can_translate ? [...MODES, TRANSLATE_MODE] : MODES).map(m => (
              <button key={m[0]} className={mode === m[0] ? 'sel' : ''} onClick={() => { setMode(m[0]); setPop(null); }}>
                <span>{m[1]}<small>{m[2]}</small></span>{mode === m[0] && <Icon name="tick" size={16} className="ml-auto text-orange" />}
              </button>
            ))}
            <div className="ph">About</div>
            <button onClick={() => { setPop(null); if (mode !== 'general') setMode('general'); openClientPicker(app.departments, pickClient); }}>
              <Icon name="users" size={16} /><span>{client ? 'Change client' : 'Choose a client'}<small>Replies shaped to what they told us</small></span>
            </button>
          </div>
        )}
        {pop === 'scope' && (
          /* PRD §6 FR-CHAT-06: only permitted scopes are listed; the server enforces the same rule. */
          <div className="pop" style={{ left: 104 }} role="listbox">
            <div className="ph">Search in</div>
            <button className={!scope ? 'sel' : ''} onClick={() => { setScope(null); setPop(null); }}>
              <span>Company Knowledge<small>Everything you are allowed to see</small></span>{!scope && <Icon name="tick" size={16} className="ml-auto text-orange" />}
            </button>
            {app.departments.map(d => (
              <button key={d.id} className={scope === d.name ? 'sel' : ''} onClick={() => { setScope(d.name); setPop(null); }}>
                <span>{d.name}</span>{scope === d.name && <Icon name="tick" size={16} className="ml-auto text-orange" />}
              </button>
            ))}
            <div className="ph">Also use</div>
            <button role="switch" aria-checked={web} className={web ? 'sel' : ''} onClick={() => { setWeb(!web); setPop(null); toast(web ? 'Web Search off: office answers only' : 'Web Search on: answers use the internet'); }}>
              <Icon name="globe" size={16} /><span>Web Search<small>Current information from the internet, with links</small></span>{web && <Icon name="tick" size={16} className="ml-auto text-orange" />}
            </button>
          </div>
        )}
      </div>
    </div>
  );
}

/* Owner 2026-10-21 "2-3 messages, very easy": lines starting with ">> " are messages to send to the client. Each is its own bubble
   with a Copy button (one action per bubble, nothing to select by hand); everything else stays short plain text. */
function Inline({ text }: { text: string }) {
  /* **bold** like ChatGPT; everything else is plain text (no HTML is ever injected). */
  const parts = text.split(/(\*\*[^*]+\*\*)/g);
  return <>{parts.map((p, k) => /^\*\*[^*]+\*\*$/.test(p) ? <strong key={k} className="font-semibold text-ink">{p.slice(2, -2)}</strong> : <span key={k}>{p}</span>)}</>;
}

/* Owner 2026-10-21 "like ChatGPT, bold headings, easy to copy, very simple": bold headings, real lists, and every message to send
   to the client (lines starting with ">> ") in its own bubble with a Copy button. */
function AnswerBody({ text, className = '' }: { text: string; className?: string }) {
  const lines = text.split('\n');
  const out: React.ReactNode[] = [];
  let list: { ordered: boolean; items: string[] } | null = null;
  const flush = () => {
    if (!list) return;
    const L = list; list = null;
    out.push(L.ordered
      ? <ol key={out.length} className="list-decimal pl-5 space-y-1">{L.items.map((t, k) => <li key={k}><Inline text={t} /></li>)}</ol>
      : <ul key={out.length} className="list-disc pl-5 space-y-1">{L.items.map((t, k) => <li key={k}><Inline text={t} /></li>)}</ul>);
  };
  for (const raw of lines) {
    const line = raw.trim();
    if (!line) { flush(); continue; }
    if (line.startsWith('>>')) {
      flush();
      const msg = line.replace(/^>>\s?/, '');
      out.push(
        <div key={out.length} className="flex items-start gap-2 rounded-2xl border border-line bg-white px-3.5 py-2.5 shadow-sm">
          <span className="flex-1 whitespace-pre-wrap">{msg}</span>
          <button className="btn ghost sm !px-2 shrink-0" title="Copy message" aria-label="Copy message"
            onClick={() => copyWithToast(msg.replace(/\*\*/g, ''))}><Icon name="copy" size={15} /></button>
        </div>);
      continue;
    }
    const ul = line.match(/^[-•]\s+(.*)$/), ol = line.match(/^\d+[.)]\s+(.*)$/);
    if (ul || ol) {
      const ordered = !!ol;
      if (!list || list.ordered !== ordered) { flush(); list = { ordered, items: [] }; }
      list.items.push((ul || ol)![1]);
      continue;
    }
    flush();
    const heading = /^\*\*[^*]+\*\*:?$/.test(line) || /^option\s*\d/i.test(line);
    out.push(heading
      ? <div key={out.length} className="font-semibold text-ink mt-1 -mb-1">{line.replace(/\*\*/g, '').replace(/:$/, '')}</div>
      : <p key={out.length}><Inline text={line} /></p>);
  }
  flush();
  return <div className={`answer flex flex-col gap-2 !whitespace-normal ${className}`}>{out}</div>;
}

/* Owner 2026-10-21 "very interactive": one tap refines the last answer in the same chat (the chat remembers the situation). */
const REFINE = ['Make it shorter', 'Make it friendlier', 'Make it more firm but still polite', 'Write the explanation in Roman Urdu'];
const REFINE_LABEL: Record<string, string> = { 'Make it shorter': 'Shorter', 'Make it friendlier': 'Friendlier',
  'Make it more firm but still polite': 'More firm (polite)', 'Write the explanation in Roman Urdu': 'In Roman Urdu' };

function SourceChip({ s, onClick }: { s: Source; onClick: () => void }) {
  return (
    <button className="src" onClick={onClick}>
      <Icon name="doc" size={15} />{s.title}{s.section && <small>· {s.section}</small>}<small>· v{s.version}</small>
    </button>
  );
}

/* PRD §6 FR-CHAT-07 cited-source drawer: title, section, version and updated date (FR-CHAT-04). */
function openSources(sources: Source[]) {
  openDrawer(close => (
    <div>
      <div className="flex items-center"><h2 className="text-xl font-extrabold">Sources</h2><span className="flex-1" />
        <button className="btn ghost sm" onClick={close} aria-label="Close"><Icon name="x" size={18} /></button></div>
      <p className="hint mt-1 mb-4">Approved company documents this answer was written from.</p>
      <div className="grid gap-3">
        {sources.map((s, k) => (
          <div key={k} className="card !p-4 shadow-none">
            <div className="flex items-center gap-2 font-bold"><span className="chip orange">{k + 1}</span>{s.title}</div>
            <dl className="kv mt-2.5 text-[13.5px]">
              <dt>Section</dt><dd>{s.section || '—'}</dd><dt>Version</dt><dd>v{s.version}</dd><dt>Effective</dt><dd>{s.updated ? new Date(s.updated).toLocaleDateString() : '—'}</dd>
            </dl>
          </div>
        ))}
      </div>
    </div>
  ));
}

/* QA 2026-10-25: click an image to see it full size (on a checkerboard, so transparency is visible) */
function zoom(src: string) {
  openDrawer(close => (
    <div>
      <div className="flex items-center"><h2 className="text-xl font-extrabold">Image</h2><span className="flex-1" />
        <a className="btn sm" href={src} download="quixotic-image.png"><Icon name="down" size={15} /> Download</a>
        <button className="btn ghost sm" onClick={close} aria-label="Close"><Icon name="x" size={18} /></button></div>
      <div className="checker rounded-2xl mt-4"><img src={src} alt="" className="w-full rounded-2xl border border-line" /></div>
    </div>
  ));
}

function Message({ m, i, last = false, pickClient, showGuide, update, retry, submit }: { m: Msg; i: number; last?: boolean; pickClient: (c: ClientRef) => void; showGuide: (g: ClientGuide) => void; update: (i: number, p: any) => void; retry: (i: number, q: string) => void; submit: (q: string, mode?: string) => void }) {
  const app = useApp();
  if (m.role === 'user') return (
    <div className="msg-u">
      {m.images && m.images.length > 0 && <div className="flex flex-wrap gap-2 mb-1.5 justify-end">{m.images.map((u, k) => (
        <button key={k} className="relative" aria-label={`Open image ${k + 1}`} title="Open" onClick={() => zoom(u)}>
          <img src={u} alt="" className="h-24 max-w-[180px] object-cover rounded-xl" />
          {m.images!.length > 1 && <span className="absolute bottom-1 left-1 px-1.5 rounded-md bg-ink/80 text-white text-[11px] font-bold">Image {k + 1}</span>}
        </button>))}</div>}
      {m.text}
    </div>);
  const av = <span className="w-[30px] h-[30px] mt-0.5 rounded-full bg-orange text-white grid place-items-center flex-none"><svg viewBox="0 0 24 24" width="16" height="16" fill="#fff"><path d="M12 3l2.2 6.8L21 12l-6.8 2.2L12 21l-2.2-6.8L3 12l6.8-2.2z" /></svg></span>;
  const wrap = (body: React.ReactNode) => <div className="flex gap-3 items-start">{av}<div className="flex-1 min-w-0">{body}</div></div>;
  if ('loading' in m) return wrap(<div className="flex items-center gap-3"><div className="typing" aria-label="Writing an answer"><i /><i /><i /></div>{m.note && <small className="text-muted">{m.note}</small>}</div>);
  if ('error' in m) return wrap(<>
    <Banner kind="err">{m.error}</Banner>
    <button className="btn sm mt-2.5" onClick={() => retry(i, m.question)}><Icon name="refresh" size={15} /> Retry</button>
  </>);
  if (m.kind === 'translate') return wrap(<>
    <div className="label mb-2">{m.source ? `${m.source} → ${m.target}` : `${m.target || 'English'} translation`}</div>
    <div className="card !p-4 shadow-none whitespace-pre-wrap">{m.english}</div>
    <div className="flex items-center gap-2 mt-2.5">
      <button className="btn sm" onClick={() => copyWithToast(m.english)}><Icon name="copy" size={15} /> Copy</button>
      <small className="text-muted">Check names, prices and dates before sending.</small>
    </div>
  </>);
  if (m.kind === 'search') return wrap(m.results.length ? (<>
    <div className="label mb-2">Best match</div><Hit r={m.results[0]} k={0} />
    {m.results.length > 1 && <details className="more mt-2.5"><summary>Show {m.results.length - 1} more match{m.results.length > 2 ? 'es' : ''}</summary>
      <div className="flex flex-col gap-2.5 mt-2">{m.results.slice(1).map((r, k) => <Hit key={k} r={r} k={k + 1} />)}</div></details>}
  </>) : <div className="notice"><b>Nothing found.</b> No approved knowledge matches this search.</div>);

  const gap = m.found === false;                                   // offer Report missing information
  const low = m.confidence !== 'general' && (m.confidence === 'low' || gap);
  const [cl, cc] = CONF[m.confidence || 'low'] || CONF.low;
  const [first, ...rest] = m.answer.split('\n');
  const feedback = async (helpful: boolean) => {
    try { await api('/v1/feedback', { method: 'POST', body: { query_id: m.query_id, helpful } }); update(i, { helpful }); toast(helpful ? 'Thanks! I’ll remember what worked.' : 'Thanks — I’ll avoid this next time.'); }
    catch (e) { toast((e as Error).message); }
  };
  const reason = async (r: string) => {
    if ((m.reasons || []).includes(r)) return;
    try { await api('/v1/feedback', { method: 'POST', body: { query_id: m.query_id, note: r } }); update(i, { reasons: [...(m.reasons || []), r] }); toast('Noted: ' + r.toLowerCase()); }
    catch (e) { toast((e as Error).message); }
  };
  /* PRD §6 FR-CHAT-04 "Offer Report missing information": the question becomes a de-duplicated gap for its department's owners (§9).
     People who can add knowledge may also answer it straight away. */
  const report = () => openModal('Report missing information', close => <ReportGap m={m} canAdd={can(app.me, 'propose_knowledge')} close={close} />);
  return wrap(<>
    {low ? <div className="notice"><b>{first}</b>{rest.length > 0 && <AnswerBody text={rest.join('\n').trim()} className="mt-1.5" />}</div>
      : <AnswerBody text={m.answer} />}
    <div className="flex flex-wrap gap-2 items-center mt-3"><span className={`chip dot ${cc}`}>{cl}</span></div>
    {(m as any).web_sources?.length > 0 && (            /* owner 2026-10-24 Web Search: where the answer came from */
      <div className="flex flex-wrap gap-2 mt-3">
        {(m as any).web_sources.slice(0, 5).map((w: { title: string; url: string }, k: number) => (
          <a key={k} className="src" href={w.url} target="_blank" rel="noopener noreferrer nofollow" title={w.url}>
            <Icon name="globe" size={14} />{(w.title || new URL(w.url).hostname).slice(0, 48)}</a>))}
      </div>
    )}
    {m.sources.length > 0 && (
      <div className="flex flex-wrap gap-2 mt-3">
        {m.sources.slice(0, 2).map((s, k) => <SourceChip key={k} s={s} onClick={() => openSources(m.sources)} />)}
        {m.sources.length > 2 && <button className="src !bg-canvas !text-ink-2 border border-line" onClick={() => openSources(m.sources)}>+{m.sources.length - 2} more</button>}
      </div>
    )}
    {gap ? (
      <div className="flex flex-wrap gap-2 mt-3.5">
        <button className="btn sm" onClick={report}><Icon name="plus" size={15} /> Report missing information</button>
        <button className="btn sm" onClick={() => submit(m.question, 'search')}><Icon name="search" size={15} /> Search documents</button>
      </div>
    ) : (<>
      <div className="flex items-center gap-1 mt-3.5 text-muted">
        <button className="btn ghost sm !px-2" title="Copy" aria-label="Copy answer" onClick={() => copyWithToast(m.answer.replace(/^>>\s?/gm, '').replace(/\*\*/g, ''))}><Icon name="copy" size={15} /></button>
        <button className={`btn ghost sm !px-2 ${m.helpful === true ? '!text-good' : ''}`} title="Helpful" aria-label="Helpful" aria-pressed={m.helpful === true} onClick={() => feedback(true)}><Icon name="up" size={15} /></button>
        <button className={`btn ghost sm !px-2 ${m.helpful === false ? '!text-bad' : ''}`} title="Not helpful" aria-label="Not helpful" aria-pressed={m.helpful === false} onClick={() => feedback(false)}><Icon name="down" size={15} /></button>
      </div>
      {last && (/quick questions|^\s*1[.)]/im.test(m.answer)
        ? <div className="flex flex-wrap gap-1.5 mt-2.5"><span className="hint w-full">Reply with the details, or:</span>
            <button className="chipbtn" onClick={() => submit('Skip the questions and just give me 3 options with your best assumptions.')}>Skip, just give me options</button></div>
        : <div className="flex flex-wrap gap-1.5 mt-2.5">{REFINE.map(r => <button key={r} className="chipbtn" onClick={() => submit(r)}>{REFINE_LABEL[r]}</button>)}</div>)}
      {m.helpful === false && (
        <div className="mt-2.5"><span className="hint">What was wrong? <span className="opacity-80">(optional — it helps me learn)</span></span>
          <div className="flex flex-wrap gap-1.5 mt-1.5">{REASONS.map(r => <button key={r} className={`chipbtn ${(m.reasons || []).includes(r) ? 'on' : ''}`} onClick={() => reason(r)}>{r}</button>)}</div>
        </div>
      )}
    </>)}
    {last && m.guide && <GuideCard key={m.guide.client?.id || 'none'} guide={m.guide} onClient={pickClient} onChange={showGuide} />}
  </>);
}

function Hit({ r, k }: { r: { source: string; text: string }; k: number }) {
  return (
    <div className="border border-line rounded-[14px] px-3.5 py-3 bg-white">
      <div className="font-bold text-[13.5px] mb-1 flex gap-2 items-center"><span className="chip orange">{k + 1}</span>{r.source}</div>
      <div className="text-ink-2 text-sm">{r.text}</div>
    </div>
  );
}


function ReportGap({ m, canAdd, close }: { m: { question: string; query_id?: string; gap_id?: string }; canAdd: boolean; close: () => void }) {
  const [comment, setComment] = useState(''); const a = useAction();
  const send = () => a.run(async () => {
    await api('/v1/knowledge-gaps/report', { method: 'POST', body: { query_id: m.query_id, comment: comment.trim() || null } });
    close(); toast('Reported. The people who keep this knowledge up to date will see it.');
  });
  return (<>
    <p className="text-ink-2 mb-3">The knowledge owners for your department will see this question: <b>“{m.question}”</b></p>
    <div className="field mb-4"><label htmlFor="rg-c">Anything that would help? <span className="hint">(optional)</span></label>
      <textarea id="rg-c" className="textarea min-h-[90px]" maxLength={1000} value={comment} onChange={e => setComment(e.target.value)} placeholder="e.g. Customers ask this every day" /></div>
    {a.error && <Banner kind="err" className="mb-3">{a.error}</Banner>}
    <div className="flex flex-wrap justify-end gap-3">
      {canAdd && <button className="btn" onClick={() => { session.set('qb_prefill', JSON.stringify({ title: m.question, gap_id: m.gap_id })); close(); go('add'); }}>Add this information myself</button>}
      <button className="btn" onClick={close}>Cancel</button><button className="btn primary" disabled={a.busy || !m.query_id} onClick={send}>Report</button></div>
  </>);
}
