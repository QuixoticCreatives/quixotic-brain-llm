// Get-to-know reminder under every suggested reply (owner 2026-12-24; same wording as the website, web/src/components/ClientGuide.tsx).
// The reply always comes first; this only reminds. Questions come from POST /v1/clients/reminder (backend/api/v1/clients.py),
// which makes no AI call and saves nothing. MBTI policy (docs/MBTI_POLICY.md): plain questions and tips, never a type.

export async function fetchReminder({api,clientId,latest}){
  const body={...(clientId?{client_id:clientId}:{}),latest:String(latest||'').slice(0,1000)};
  return api('/v1/clients/reminder',{method:'POST',body});
}

export function reminderView(guide,{notYet=new Set()}={}){
  const hidden={show:false,title:'',text:'',askedPrompt:null,questions:[],tips:[]};
  if(!guide) return hidden;
  const c=guide.client,tips=guide.tips||[],questions=guide.hold?[]:(guide.next_questions||[]);
  const title=c?c.name:'Get to know this client';
  if(guide.hold) return {...hidden,show:true,title,tips,text:'They sound upset. Help with this first and leave the questions for later.'};
  const text=c?(questions.length?'Ask next, when it feels natural.':''):
    'New chat: ask these when it feels natural. Create their Mini Brain on the Client Brain tab to save the answers.';
  const askedPrompt=c&&guide.status==='not_asked'&&!notYet.has(c.id)?`Have you asked ${c.name} the get-to-know-you questions?`:null;
  if(!questions.length&&!tips.length&&!askedPrompt) return hidden;
  return {show:true,title,text,askedPrompt,questions,tips};
}
