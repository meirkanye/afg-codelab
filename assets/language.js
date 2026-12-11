// Switch only authored interface text. Inputs, program listings and personal notes stay intact.
(() => {
  const dictionary = JSON.parse(document.querySelector('#translations').textContent);
  const keys = Object.keys(dictionary).sort((a,b) => b.length-a.length);
  const escapePattern = s => Array.from(s, c => '^$\\.*+?()[]{}|'.includes(c) ? '\\'+c : c).join('');
  const pattern = keys.length ? new RegExp(keys.map(escapePattern).join('|'),'gu') : null;
  const textNodes = [];
  const walk = document.createTreeWalker(document.body,NodeFilter.SHOW_TEXT);
  while(walk.nextNode()) {
    const node = walk.currentNode;
    if(!node.parentElement.closest('script,style,textarea,pre,code,[data-verbatim],.languages') && node.data.trim())
      textNodes.push([node,node.data]);
  }
  let active = 'kk';
  const translate = source => pattern ? source.replace(pattern,key => dictionary[key][active==='ru'?1:0]) : source;
  function apply(lang) {
    active = lang === 'ru' ? 'ru' : 'kk';
    document.documentElement.lang = active;
    for(const [node,original] of textNodes) node.data = translate(original);
    for(const out of document.querySelectorAll('output[data-message]')) out.textContent=translate(out.dataset.message);
    for(const b of document.querySelectorAll('[data-lang]')) b.setAttribute('aria-pressed',String(b.dataset.lang===active));
  }
  for(const b of document.querySelectorAll('[data-lang]')) b.onclick=()=>{
    apply(b.dataset.lang);
    try { localStorage.setItem('afg.language',active); } catch {}
  };
  window.afgPracticeMessage=(out,message)=>{out.dataset.message=message;out.textContent=translate(message)};
  try { apply(localStorage.getItem('afg.language')); } catch { apply('kk'); }

  const solution = document.querySelector('#solution');
  if (solution) {
    const fields = [...solution.querySelectorAll('textarea[required]')];
    function showError(field, invalid) {
      field.setAttribute('aria-invalid', String(invalid));
      document.getElementById(field.getAttribute('aria-describedby')).hidden = !invalid;
    }
    function validate() {
      const missing = fields.filter(field => !field.value.trim());
      for (const field of fields) showError(field, missing.includes(field));
      if (missing.length) missing[0].focus();
      return missing.length === 0;
    }
    solution.addEventListener('invalid', event => {
      event.preventDefault();
      validate();
    }, true);
    solution.addEventListener('submit', event => {
      if (event.submitter && ['hint','tutor'].includes(event.submitter.value)) return;
      if (!validate()) event.preventDefault();
    });
    for (const field of fields) field.addEventListener('input', () => {
      if (field.value.trim()) showError(field, false);
    });
  }
})();
