document.addEventListener("DOMContentLoaded",()=>{
 const csrf=document.querySelector('meta[name="csrf-token"]')?.content;
 const escapeHTML=value=>String(value).replace(/[&<>"']/g,char=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[char]));
 const eventSelect=document.getElementById("kiosk-event");
 if(eventSelect){
  async function loadSessions(){
   const select=document.getElementById("kiosk-session");
   select.innerHTML='<option value="">Loading...</option>';
   if(!eventSelect.value)return;
   const res=await fetch("/api/sessions/"+eventSelect.value);const data=await res.json();
   select.innerHTML='<option value="">Choose session</option>'+data.map(s=>`<option value="${s.id}">${escapeHTML(s.name)}</option>`).join("");
   document.getElementById("capacity-list").innerHTML=data.map(s=>`<div class="mb-3"><div class="d-flex justify-content-between"><strong>${escapeHTML(s.name)}</strong><span>${s.checked}/${s.capacity}</span></div><div class="progress"><div class="progress-bar" style="width:${s.capacity?Math.min(100,s.checked/s.capacity*100):0}%"></div></div></div>`).join("");
  }
  async function refreshCapacity(){
   if(!eventSelect.value)return;
   try{
    const res=await fetch("/api/sessions/"+eventSelect.value);const data=await res.json();
    document.getElementById("capacity-list").innerHTML=data.map(s=>`<div class="mb-3"><div class="d-flex justify-content-between"><strong>${escapeHTML(s.name)}</strong><span>${s.checked}/${s.capacity}</span></div><div class="progress"><div class="progress-bar" style="width:${s.capacity?Math.min(100,s.checked/s.capacity*100):0}%"></div></div></div>`).join("");
   }catch(e){}
  }
  eventSelect.addEventListener("change",loadSessions);
  document.getElementById("checkin-btn").addEventListener("click",async()=>{
   const result=document.getElementById("checkin-result"),btn=document.getElementById("checkin-btn");
   result.innerHTML='<div class="text-muted">Verifying token…</div>';btn.disabled=true;
   try{
    const res=await fetch("/api/checkin",{method:"POST",headers:{"Content-Type":"application/json","X-CSRFToken":csrf||""},body:JSON.stringify({token:document.getElementById("token").value,participant_id:document.getElementById("participant-id").value,event_id:Number(eventSelect.value),session_id:Number(document.getElementById("kiosk-session").value),idempotency_key:crypto.randomUUID()})});
    const data=await res.json();
    result.className="";
    const details=data.participant?`<p>${escapeHTML(data.participant.name)} · ${escapeHTML(data.participant.participant_id)}</p><p>${escapeHTML(data.participant.event)} / ${escapeHTML(data.participant.session)}</p><p>Checked in: ${escapeHTML(new Date(data.participant.checked_in_at).toLocaleString())}</p>`:"";
    result.innerHTML=`<div class="${res.ok?'kiosk-result-success':'kiosk-result-error'}"><strong>${res.ok?'CHECK-IN SUCCESSFUL':'CHECK-IN REJECTED'}</strong><p class="mb-0">${escapeHTML(data.message)}</p>${details}</div>`;
    if(res.ok&&eventSelect.value){loadSessions();document.getElementById("token").value="";document.getElementById("participant-id").value=""}
   }catch(e){result.innerHTML='<div class="kiosk-result-error"><strong>Network failure</strong><p>Unable to reach EventSync. Retry safely.</p></div>'}
   btn.disabled=false;
  });
  document.getElementById("manual-checkin-btn").addEventListener("click",()=>{
   if(!document.getElementById("participant-id").value.trim()){
    document.getElementById("checkin-result").innerHTML='<div class="kiosk-result-error">Enter a Participant ID.</div>';
    return;
   }
   document.getElementById("token").value="";
   document.getElementById("checkin-btn").click();
  });
  setInterval(refreshCapacity,5000);
   const scanButton=document.getElementById("scan-qr-btn");
   if(scanButton){
    let stream=null, scanning=false;
    scanButton.addEventListener("click",async()=>{
     if(scanning){
      scanning=false;
      if(stream)stream.getTracks().forEach(track=>track.stop());
      document.getElementById("qr-video").classList.add("d-none");
      scanButton.textContent="Scan QR with camera";
      return;
     }
     if(!("BarcodeDetector" in window)){
      document.getElementById("checkin-result").innerHTML='<div class="kiosk-result-error"><strong>Camera scan unavailable</strong><p>Use manual token entry in this browser.</p></div>';
      return;
     }
     try{
      stream=await navigator.mediaDevices.getUserMedia({video:{facingMode:"environment"}});
      const video=document.getElementById("qr-video");
      video.srcObject=stream;video.classList.remove("d-none");await video.play();
      scanning=true;scanButton.textContent="Stop camera";
      const detector=new BarcodeDetector({formats:["qr_code"]});
      const scan=async()=>{
       if(!scanning)return;
       try{
        const codes=await detector.detect(video);
        if(codes.length){
         let value=codes[0].rawValue;
         try{const url=new URL(value);value=url.searchParams.get("token")||value}catch(e){}
         document.getElementById("token").value=value;
         document.getElementById("participant-id").value="";
         scanning=false;stream.getTracks().forEach(track=>track.stop());
         video.classList.add("d-none");scanButton.textContent="Scan QR with camera";
         document.getElementById("checkin-btn").click();
         return;
        }
       }catch(e){}
       requestAnimationFrame(scan);
      };
      scan();
     }catch(e){
      document.getElementById("checkin-result").innerHTML='<div class="kiosk-result-error"><strong>Camera permission denied</strong><p>Allow camera access or enter the token manually.</p></div>';
     }
    });
   }
 }
 function updateNetwork(){
  document.getElementById("network-dot").style.background=navigator.onLine?"#22c55e":"#ef4444";
  document.getElementById("network-text").textContent=navigator.onLine?"Online — kiosk ready":"Offline — reconnecting";
 }
 window.addEventListener("online",updateNetwork);window.addEventListener("offline",updateNetwork);if(document.getElementById("network-dot"))updateNetwork();

 if(document.getElementById("metric-cards")){
  let sessionChart,compareChart;
  async function refresh(){
   try{
    const res=await fetch("/api/dashboard");if(!res.ok)throw Error();
    const d=await res.json();
    document.getElementById("live-status").textContent="Live";document.getElementById("live-status").className="live-badge";
    document.getElementById("last-updated").textContent="Last updated: "+new Date(d.updated).toLocaleTimeString();
    const metrics=[["Total events",d.events],["Registered",d.registered],["Checked in",d.checked],["Remaining seats",d.remaining],["Attendance",d.percentage+"%"],["Active sessions",d.active_sessions]];
    document.getElementById("metric-cards").innerHTML=metrics.map(m=>`<div class="col-sm-6 col-xl-2"><div class="metric-card"><span>${m[0]}</span><strong>${m[1]}</strong></div></div>`).join("");
    document.getElementById("event-summary").innerHTML=d.events_summary.map(e=>{const p=e.registered?e.checked/e.registered*100:0;return `<tr><td>${escapeHTML(e.name)}</td><td>${e.registered}</td><td>${e.checked}</td><td><div class="progress"><div class="progress-bar" style="width:${p}%"></div></div></td></tr>`}).join("")||'<tr><td colspan="4">No events</td></tr>';
    document.getElementById("recent-checkins").innerHTML=d.recent.map(r=>`<div class="activity-item"><strong>${escapeHTML(r.name)}</strong><span>${new Date(r.time).toLocaleTimeString()}</span></div>`).join("")||'<p class="text-muted">No recent check-ins.</p>';
    const labels=d.sessions_summary.map(s=>s.name);
    if(!sessionChart){sessionChart=new Chart(document.getElementById("sessionChart"),{type:"bar",data:{labels,datasets:[{label:"Checked in",data:d.sessions_summary.map(s=>s.checked),backgroundColor:"#3976ed"}]},options:{responsive:true}})}else{sessionChart.data.labels=labels;sessionChart.data.datasets[0].data=d.sessions_summary.map(s=>s.checked);sessionChart.update()}
    if(!compareChart){compareChart=new Chart(document.getElementById("compareChart"),{type:"doughnut",data:{labels:["Checked in","Registered"],datasets:[{data:[d.checked,d.registered],backgroundColor:["#28bde6","#dce5f3"]}]},options:{responsive:true}})}else{compareChart.data.datasets[0].data=[d.checked,d.registered];compareChart.update()}
   }catch(e){document.getElementById("live-status").textContent="Stale / disconnected";document.getElementById("live-status").className="live-badge offline"}
  }
  refresh();setInterval(refresh,5000);
 }
});
