'use strict';

// Keep the same key across transport retries and a manual resubmit of an
// unresolved action. Never persist the request or its text in browser storage.
function eventSender(fetchImpl, makeId, timeoutMs = 22500) {
  let pending;
  return async event => {
    const signature = JSON.stringify(event);
    if (pending?.signature !== signature) {
      pending = {signature, body: JSON.stringify({...event, request_id: makeId()})};
    }
    const {body} = pending;
    for (let attempt = 0; attempt < 2; attempt++) {
      const controller = new AbortController();
      const timeout = setTimeout(() => controller.abort(), timeoutMs);
      try {
        const res = await fetchImpl('/api/event', {
          method: 'POST', headers: {'Content-Type': 'application/json'},
          signal: controller.signal, body
        });
        // A lost body after a 200 is as ambiguous as a lost connection.
        const data = await res.json();
        if (res.status === 503 && !attempt) continue;
        if (res.status < 500) pending = undefined;
        return {res, data};
      } catch (error) {
        if (attempt) throw error;
      } finally {
        clearTimeout(timeout);
      }
    }
  };
}

if (typeof module !== 'undefined') module.exports = {eventSender};
