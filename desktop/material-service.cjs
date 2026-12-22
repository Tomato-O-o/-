'use strict';

// Recover the local listener only. A timeout can mean busy indexing, not a dead process.
function materialService(check, start, now = Date.now) {
  let checking = false;
  let nextAttempt = 0;
  let failures = 0;
  return async () => {
    if (checking || now() < nextAttempt) {
      return;
    }
    checking = true;
    try {
      await check();
      failures = 0;
    } catch (error) {
      if (error.cause?.code !== 'ECONNREFUSED' || failures >= 3) {
        return;
      }
      failures += 1;
      nextAttempt = now() + 30000;
      try {
        await start();
      } catch {
        console.warn('素材服务未恢复，请检查本机服务状态。');
      }
    } finally {
      checking = false;
    }
  };
}

module.exports = { materialService };
