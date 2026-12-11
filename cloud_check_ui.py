"""Accessible interactions for the cloud-check dashboard."""
SCRIPT = '''<dialog id="entry-confirm" aria-labelledby="entry-confirm-title"><h2 id="entry-confirm-title">ยืนยันการบันทึก</h2><p>ต้องการบันทึกผลตรวจรายการนี้ใช่หรือไม่?</p><div class="dialog-actions"><button type="button" id="entry-cancel">กลับไปแก้ไข</button><button type="button" id="entry-accept">ยืนยันบันทึก</button></div></dialog>
<div id="save-toast" role="status" aria-live="polite" hidden>บันทึกรายการเรียบร้อยแล้ว</div>
<script>
(() => {
  const tabs=[...document.querySelectorAll('.period-tabs [role="tab"]')];
  function select(tab){
    tabs.forEach(t=>{
      const active=t===tab;
      t.setAttribute('aria-selected',String(active));
      t.tabIndex=active?0:-1;
      const panel=document.getElementById(t.getAttribute('aria-controls'));
      if(panel) panel.hidden=!active;
    });
  }
  tabs.forEach((t,i)=>{
    t.addEventListener('click',()=>select(t));
    t.addEventListener('keydown',e=>{
      if(!['ArrowRight','ArrowLeft','Home','End'].includes(e.key))return;
      e.preventDefault();
      const next=e.key==='Home'?0:e.key==='End'?tabs.length-1:(i+(e.key==='ArrowRight'?1:-1)+tabs.length)%tabs.length;
      select(tabs[next]);tabs[next].focus();
    });
  });
  if(tabs.length) select(tabs[0]);
  document.querySelectorAll('a[href="#manual"]').forEach(link=>link.addEventListener('click',()=>{
    const details=document.querySelector('#manual details');if(details)details.open=true;
  }));
  const form=document.querySelector('#manual form'),dialog=document.getElementById('entry-confirm');
  if(form && dialog){
    form.addEventListener('submit',e=>{
      if(!form.checkValidity())return;
      e.preventDefault();
      if(typeof dialog.showModal==='function')dialog.showModal();
      else if(window.confirm('ยืนยันการบันทึกรายการนี้?'))form.submit();
    });
    document.getElementById('entry-cancel').addEventListener('click',()=>dialog.close());
    document.getElementById('entry-accept').addEventListener('click',()=>{dialog.close();form.submit()});
  }
  const params=new URLSearchParams(location.search);
  if(params.get('saved')==='1'){
    const toast=document.getElementById('save-toast');toast.hidden=false;
    setTimeout(()=>toast.hidden=true,5000);
    params.delete('saved');history.replaceState(null,'',location.pathname+(params.size?'?'+params:'')+location.hash);
  }
})();
</script>'''
