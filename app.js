document.addEventListener('DOMContentLoaded',()=>{
  const modal=document.getElementById('contact-modal');
  document.querySelectorAll('[data-open-contact]').forEach(b=>b.addEventListener('click',()=>{modal?.classList.add('open');modal?.setAttribute('aria-hidden','false')}));
  document.querySelectorAll('[data-close-contact]').forEach(b=>b.addEventListener('click',()=>{modal?.classList.remove('open');modal?.setAttribute('aria-hidden','true')}));
  modal?.addEventListener('click',e=>{if(e.target===modal){modal.classList.remove('open');modal.setAttribute('aria-hidden','true')}});
  document.addEventListener('keydown',e=>{if(e.key==='Escape'){modal?.classList.remove('open');document.getElementById('lightbox')?.classList.remove('open')}});
  const liveSearch=document.getElementById('live-search');
  liveSearch?.addEventListener('input',()=>{const needle=liveSearch.value.trim().toLocaleLowerCase('ru');let visible=0;document.querySelectorAll('.mod-card').forEach(card=>{const match=card.textContent.toLocaleLowerCase('ru').includes(needle);card.hidden=!match;if(match)visible++});const count=document.getElementById('visible-count');if(count)count.textContent=visible});
  const sort=document.getElementById('sort-select'); sort?.addEventListener('change',()=>{const u=new URL(location.href);u.searchParams.set('sort',sort.value);location.href=u.pathname+u.search+'#catalog'});
  const refreshSource=()=>{document.querySelectorAll('.source-selector').forEach(box=>{const form=box.closest('form');const src=form?.querySelector('input[name="source"]:checked')?.value;form?.querySelectorAll('.file-source').forEach(el=>el.classList.toggle('hidden',src!=='ZIP'));form?.querySelectorAll('.modsfire-fields').forEach(el=>el.classList.toggle('hidden',src!=='ModsFire'));const file=form?.querySelector('input[name="modfile"]');if(file)file.required=src==='ZIP'&&!form.action.includes('/edit')})};
  document.querySelectorAll('input[name="source"]').forEach(r=>r.addEventListener('change',refreshSource));refreshSource();
  const lb=document.getElementById('lightbox');document.querySelectorAll('[data-lightbox]').forEach(el=>el.addEventListener('click',()=>{lb?.querySelector('img')?.setAttribute('src',el.dataset.lightbox);lb?.classList.add('open')}));lb?.querySelector('button')?.addEventListener('click',()=>lb.classList.remove('open'));lb?.addEventListener('click',e=>{if(e.target===lb)lb.classList.remove('open')});
  document.querySelectorAll('[data-scroll-add]').forEach(a=>a.addEventListener('click',e=>{const target=document.getElementById('add-mod');if(target){e.preventDefault();target.scrollIntoView({behavior:'smooth'})}}));
  // Native multi-select limit hint for gallery input.
  document.querySelectorAll('input[name="gallery"]').forEach(input=>input.addEventListener('change',()=>{if(input.files.length>5){alert('Можно выбрать не более пяти дополнительных скриншотов.');input.value=''}}));
  document.querySelectorAll('.rating-form').forEach(form=>{const buttons=[...form.querySelectorAll('button')];buttons.forEach((button,i)=>{button.addEventListener('mouseenter',()=>buttons.forEach((b,j)=>b.style.color=j<=i?'#ffb36e':'#785133'));button.addEventListener('mouseleave',()=>buttons.forEach(b=>b.style.color=''))})});
});
