import {nature} from './nature.js';
nature(document.querySelector('#hero-nature'));

const tabs=[...document.querySelectorAll('.setup-step')];
const copy=document.querySelector('#terminal-copy');
const feedback=document.querySelector('#terminal-feedback');
const commands=['install-command','terminal-search-command','terminal-open-command'];
const names=['setup','search','open'];

function selectStep(index,focus=false){
 for(const [i,tab] of tabs.entries()){
  tab.setAttribute('aria-selected',String(i===index));
  tab.tabIndex=i===index?0:-1;
  document.getElementById(tab.getAttribute('aria-controls')).hidden=i!==index;
 }
 const label=copy.querySelector('.copy-label');
 copy.dataset.copy=commands[index];
 copy.setAttribute('aria-label','Copy '+names[index]+(index===0?' commands':' command'));
 label.textContent='Copy '+names[index];
 document.querySelector('#terminal-step-label').textContent=String(index+1).padStart(2,'0')+' / '+names[index].toUpperCase();
 feedback.textContent='';
 if(focus)tabs[index].focus({preventScroll:true});
}
for(const [index,tab] of tabs.entries()){
 tab.onclick=()=>selectStep(index);
 tab.onkeydown=event=>{
  let target;
  if(event.key==='ArrowDown'||event.key==='ArrowRight')target=(index+1)%tabs.length;
  else if(event.key==='ArrowUp'||event.key==='ArrowLeft')target=(index+tabs.length-1)%tabs.length;
  else if(event.key==='Home')target=0;
  else if(event.key==='End')target=tabs.length-1;
  if(target!==undefined){event.preventDefault();selectStep(target,true);}
 };
}

for(const button of document.querySelectorAll('[data-copy]'))button.onclick=async()=>{
 const target=button.dataset.copy;
 const text=document.getElementById(target).textContent;
 const label=button.querySelector('.copy-label')||button;
 try{
  await navigator.clipboard.writeText(text);
  if(button.dataset.copy!==target)return;
  label.textContent='Copied';
  feedback.textContent=target==='install-command'
   ?'Copied. Paste into a Terminal shell and press Return. Your browser opens after setup.'
   :target==='terminal-open-command'||target==='app-open-command'
    ?'Copied. Run in Terminal to open your app in a browser tab.'
    :'Copied. Run in Terminal to see search results.';
 }catch{
  if(button.dataset.copy!==target)return;
  label.textContent='Select & copy';
  const range=document.createRange();
  range.selectNodeContents(document.getElementById(target));
  const selection=window.getSelection();
  selection.removeAllRanges();selection.addRange(range);
  feedback.textContent='Select the highlighted command and copy it. Paste into Terminal to run it.';
 }
};
