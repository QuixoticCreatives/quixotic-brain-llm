import test from 'node:test';import assert from 'node:assert/strict';
import {fetchReminder,reminderView} from '../lib/reminder.js';

const q=[{id:'detail',kind:'style',ask:'Quick version or the full details?'},{id:'stream',kind:'need',ask:'What do you stream?'}];
const guide=(over={})=>({client:null,status:'not_asked',hold:false,next_questions:q,tips:[],...over});

test('new chat with no saved client: reminds to get to know them and gives two questions to copy',()=>{
  const v=reminderView(guide());
  assert.equal(v.show,true);assert.equal(v.title,'Get to know this client');
  assert.match(v.text,/Mini Brain/);assert.equal(v.askedPrompt,null);
  assert.deepEqual(v.questions.map(x=>x.ask),q.map(x=>x.ask));
});

test('saved client never asked: asks the seller if they asked, once per client',()=>{
  const g=guide({client:{id:'c1',name:'NightOwl'}});
  assert.equal(reminderView(g).askedPrompt,'Have you asked NightOwl the get-to-know-you questions?');
  assert.equal(reminderView(g,{notYet:new Set(['c1'])}).askedPrompt,null);
  assert.equal(reminderView(g,{notYet:new Set(['c1'])}).questions.length,2);  // the questions stay
});

test('upset client: help first, no questions now',()=>{
  const v=reminderView(guide({hold:true,next_questions:[]}));
  assert.equal(v.show,true);assert.match(v.text,/upset/);assert.equal(v.questions.length,0);assert.equal(v.askedPrompt,null);
});

test('everything asked: only the plain tips, no reminder; nothing at all hides the card',()=>{
  const v=reminderView(guide({client:{id:'c1',name:'N'},status:'asked',next_questions:[],tips:['Keep it short']}));
  assert.equal(v.show,true);assert.equal(v.askedPrompt,null);assert.deepEqual(v.tips,['Keep it short']);assert.equal(v.questions.length,0);
  assert.equal(reminderView(guide({client:{id:'c1',name:'N'},status:'asked',next_questions:[]})).show,false);
  assert.equal(reminderView(null).show,false);
});

test('fetch: POST with the client id and only the latest client message, never in the URL',async()=>{
  const calls=[];const api=async(path,opts)=>{calls.push([path,opts]);return guide();};
  await fetchReminder({api,clientId:'c1',latest:'hey there'});
  assert.deepEqual(calls[0],['/v1/clients/reminder',{method:'POST',body:{client_id:'c1',latest:'hey there'}}]);
  await fetchReminder({api,clientId:null,latest:'x'.repeat(1500)});
  assert.deepEqual(calls[1][1].body,{latest:'x'.repeat(1000)});
});
