import { useState } from 'react';
import { api, session } from '../api';
import { Icon } from '../icons';
import { useApp } from '../state';
import { Banner, copyWithToast, Loading, openModal, toast, useAction, useLoad } from '../ui';
import type { ClientGuide, ClientQuestion, ClientRef } from '../types';

/* Owner 2026-12-22 "get-to-know-you" questions (docs/PRD_GAPS.md "Client questions"). The reply always comes first; this card under it
   says how to talk to this client and the next two friendly questions. The server decides what is still open; nothing here guesses. */

const askedKey = (id: string) => `qb_client_asked_${id}`;       // "Not yet" is remembered for this browser session, so it is asked once

/* Dialogs render outside AppProvider, so the departments are passed in. */
type Dept = { id: string; name: string };
export function openClientPicker(departments: Dept[], onPick: (c: ClientRef) => void) {
  openModal('Which client is this about?', close => <Picker departments={departments} onPick={c => { onPick(c); close(); }} />);
}

function Picker({ departments, onPick }: { departments: Dept[]; onPick: (c: ClientRef) => void }) {
  const a = useAction();
  const [q, setQ] = useState(''); const [dept, setDept] = useState(departments.length === 1 ? departments[0].name : '');
  const found = useLoad(() => api<{ clients: { id: string; display_name: string; department?: string }[] }>(`/v1/clients?q=${encodeURIComponent(q.trim())}`), [q]);
  const name = q.trim(); const list = found.data?.clients ?? [];
  const create = () => a.run(async () => {
    const c = await api('/v1/clients', { method: 'POST', body: { display_name: name, department: dept || undefined } });
    onPick({ id: c.id, name: c.display_name });
  });
  return (<>
    <div className="field"><label htmlFor="cl-q">Client name or Discord name</label>
      <input id="cl-q" className="input" autoFocus maxLength={120} value={q} onChange={e => setQ(e.target.value)} placeholder="Type to search, or type a new name" /></div>
    {found.error && <Banner kind="err" className="mt-3">{found.error}</Banner>}
    <div className="flex flex-col gap-1.5 mt-3 max-h-[260px] overflow-auto">
      {list.map(c => (
        <button key={c.id} className="flex items-center gap-2 text-left border border-line rounded-xl px-3.5 py-2.5 hover:border-orange" onClick={() => onPick({ id: c.id, name: c.display_name })}>
          <span className="font-semibold">{c.display_name}</span>{c.department && <small className="text-muted ml-auto">{c.department}</small>}
        </button>))}
      {found.data && !list.length && <p className="hint">{name ? 'No client with this name yet.' : 'No clients yet. Type a name to add the first one.'}</p>}
    </div>
    {name && (
      <div className="flex flex-wrap items-end gap-2.5 mt-4 pt-4 border-t border-line">
        {departments.length > 1 && <div className="field flex-1 min-w-[180px]"><label htmlFor="cl-d">Department</label>
          <select id="cl-d" className="select" value={dept} onChange={e => setDept(e.target.value)}>
            <option value="">Choose…</option>{departments.map(d => <option key={d.id}>{d.name}</option>)}</select></div>}
        <button className="btn primary" disabled={a.busy || (departments.length > 1 && !dept)} onClick={create}><Icon name="plus" size={15} /> Add “{name.slice(0, 30)}”</button>
      </div>)}
    {a.error && <Banner kind="err" className="mt-3">{a.error}</Banner>}
  </>);
}

export function openClientNotes(client: ClientRef, onChange: (g: ClientGuide) => void, focus?: string) {
  openModal(`What ${client.name} told us`, () => <Notes client={client} onChange={onChange} focus={focus} />, { wide: true });
}

type Found = { question_id: string; option: string | null; quote: string };

function Notes({ client, onChange, focus }: { client: ClientRef; onChange: (g: ClientGuide) => void; focus?: string }) {
  const g = useLoad(() => api<ClientGuide>(`/v1/clients/${client.id}/guide`), [client.id]);
  const [chat, setChat] = useState(''); const [found, setFound] = useState<Record<string, Found>>({}); const [round, setRound] = useState(0);
  const a = useAction();
  const changed = (next: ClientGuide) => { g.setData(next); onChange(next); };
  const find = () => a.run(async () => {
    const r = await api<{ found: Found[] }>(`/v1/clients/${client.id}/answers/find`, { method: 'POST', body: { text: chat } });
    setFound(Object.fromEntries(r.found.map(f => [f.question_id, f]))); setRound(n => n + 1);
    toast(r.found.length ? `Found ${r.found.length}. Check each one, then press Save.` : 'No clear answers in this chat yet.');
  });
  if (g.error) return <Banner kind="err">{g.error}</Banner>;
  if (!g.data) return <Loading />;
  const lean = g.data.lean.filter(l => l.letter);
  return (<>
    <p className="hint mb-3">Save only what the client said. Never what you think they earn or can afford: every client gets the same care.</p>
    <details className="more mb-4"><summary>Find the answers in a chat</summary>
      <textarea className="textarea min-h-[100px] mt-2" aria-label="Chat with the client" maxLength={12000} value={chat} onChange={e => setChat(e.target.value)} placeholder="Paste the chat with the client here" />
      <div className="flex items-center gap-2.5 mt-2"><button className="btn sm" disabled={a.busy || !chat.trim()} onClick={find}><Icon name="search" size={15} /> {a.busy ? 'Reading…' : 'Find answers'}</button>
        <small className="text-muted">Nothing is saved until you press Save. The pasted chat is not kept.</small></div>
      {a.error && <Banner kind="err" className="mt-2">{a.error}</Banner>}
    </details>
    {(['style', 'need'] as const).map(kind => (
      <section key={kind} className="mb-4"><div className="label mb-2">{kind === 'style' ? 'How to talk to them' : 'What they need'}</div>
        <div className="flex flex-col gap-2">{g.data!.questions.filter(q => q.kind === kind).map(q => (
          <Row key={`${q.id}-${round}-${q.memory_id}`} q={q} client={client} found={q.answered ? undefined : found[q.id]} open={!q.answered && (focus === q.id || !!found[q.id])} onSaved={changed} />))}</div>
      </section>))}
    {lean.length > 0 && (
      <details className="more"><summary>How they seem to lean (for people who know MBTI)</summary>
        <ul className="list-disc pl-5 mt-2 text-sm text-ink-2 space-y-1">{lean.map(l => (
          <li key={l.axis}>Seems to lean <b>{l.letter}</b>: {l.label}{l.evidence && <> (they said “{l.evidence}”)</>}</li>))}</ul>
        <p className="hint mt-2">Only a hint from one answer each. People change, and this is never saved about the client.</p>
      </details>)}
  </>);
}

function Row({ q, client, found, open, onSaved }: { q: ClientQuestion; client: ClientRef; found?: Found; open: boolean; onSaved: (g: ClientGuide) => void }) {
  const [edit, setEdit] = useState(open); const [option, setOption] = useState(found?.option ?? ''); const [words, setWords] = useState(found?.quote ?? '');
  const a = useAction();
  const save = (declined = false) => a.run(async () => {
    onSaved(await api<ClientGuide>(`/v1/clients/${client.id}/answers`, { method: 'POST', body: { question_id: q.id, option: option || undefined, words, declined } }));
    toast('Saved');
  });
  const remove = () => a.run(async () => {
    await api(`/v1/clients/memories/${q.memory_id}`, { method: 'DELETE' });
    onSaved(await api<ClientGuide>(`/v1/clients/${client.id}/guide`)); toast('Removed');
  });
  return (
    <div className="border border-line rounded-[14px] px-3.5 py-2.5">
      <div className="flex items-start gap-2">
        <div className="flex-1 min-w-0"><div className="font-semibold text-[14px]">{q.ask}</div>
          {q.answered && <div className="text-sm text-ink-2 mt-0.5 break-words">{q.answered === 'declined' ? 'Would rather not say. Please do not ask again.' : q.answer}</div>}</div>
        <button className="btn ghost sm" aria-expanded={edit} onClick={() => setEdit(!edit)}>{edit ? 'Close' : q.answered ? 'Change' : 'Add answer'}</button>
      </div>
      {edit && (<div className="mt-2">
        {q.options.length > 0 && <div className="flex flex-wrap gap-1.5 mb-2" role="group" aria-label={q.label}>{q.options.map(o => (
          <button key={o.key} className={`chipbtn ${option === o.key ? 'on' : ''}`} aria-pressed={option === o.key} onClick={() => setOption(o.key)}>{o.label}</button>))}</div>}
        <input className="input" aria-label={`What they said: ${q.label}`} maxLength={2000} value={words} onChange={e => setWords(e.target.value)}
          placeholder={q.options.length ? 'Their own words (optional)' : 'What they said'} />
        {a.error && <Banner kind="err" className="mt-2">{a.error}</Banner>}
        <div className="flex flex-wrap gap-2 mt-2">
          <button className="btn primary sm" disabled={a.busy || (q.options.length ? !option : !words.trim())} onClick={() => save()}>Save</button>
          {q.answered !== 'declined' && <button className="btn ghost sm" disabled={a.busy} onClick={() => save(true)}>They’d rather not say</button>}
          {q.memory_id && <button className="btn ghost sm" disabled={a.busy} onClick={remove}>Remove</button>}
        </div>
      </div>)}
    </div>);
}

export function GuideCard({ guide, onClient, onChange }: { guide: ClientGuide; onClient: (c: ClientRef) => void; onChange: (g: ClientGuide) => void }) {
  const app = useApp(); const c = guide.client;
  const [notYet, setNotYet] = useState(!!c && !!session.get(askedKey(c.id)));
  const notes = (focus?: string) => c && openClientNotes(c, onChange, focus);
  return (
    <section aria-label="About this client" className="mt-4 rounded-2xl border border-line bg-white px-4 py-3.5">
      <div className="flex flex-wrap items-center gap-2">
        <Icon name="users" size={16} className="text-orange" /><b className="text-[14.5px]">{c ? c.name : 'Get to know this client'}</b><span className="flex-1" />
        {c ? <button className="btn ghost sm" onClick={() => notes()}>What they told us</button>
          : <button className="btn sm" onClick={() => openClientPicker(app.departments, onClient)}>Choose client</button>}
      </div>
      {!c && <p className="hint mt-1">Choose the client and I will shape replies to what they told us.</p>}
      {guide.tips.length > 0 && <ul className="list-disc pl-5 mt-2 text-sm text-ink-2 space-y-0.5">{guide.tips.map(t => <li key={t}>{t}</li>)}</ul>}
      {guide.hold && <p className="text-sm text-ink-2 mt-2">They sound upset. Help with this first and leave the questions for later.</p>}
      {c && guide.status === 'not_asked' && !guide.hold && !notYet && (
        <div className="mt-2.5 text-sm">Have you asked {c.name} the get-to-know-you questions?
          <div className="flex flex-wrap gap-1.5 mt-1.5">
            <button className="chipbtn" onClick={() => notes()}>Yes, or some of them</button>
            <button className="chipbtn" onClick={() => { session.set(askedKey(c.id), '1'); setNotYet(true); }}>Not yet</button>
          </div></div>)}
      {guide.next_questions.length > 0 && (<>
        <div className="label mt-3 mb-1.5">Ask next, when it feels natural</div>
        <div className="flex flex-col gap-1.5">{guide.next_questions.map(q => (
          <div key={q.id} className="flex items-center gap-1.5 rounded-xl bg-canvas pl-3 pr-1.5 py-1.5 text-[14.5px]">
            <span className="flex-1">{q.ask}</span>
            <button className="btn ghost sm !px-2" aria-label="Copy question" title="Copy question" onClick={() => copyWithToast(q.ask)}><Icon name="copy" size={15} /></button>
            {c && <button className="btn ghost sm" onClick={() => notes(q.id)}>Add answer</button>}
          </div>))}</div>
      </>)}
    </section>);
}
