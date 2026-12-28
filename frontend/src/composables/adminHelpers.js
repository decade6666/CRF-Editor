// 管理员组合函数共享的会话监听、一次性请求编号与失败文案。
export function listenForAuthChange(handler) {
  const listener = (event) => {
    if (event?.type === 'storage' && event.key !== null && event.key !== 'crf_token') return;
    handler();
  };
  window.addEventListener('crf:auth-expired', listener);
  window.addEventListener('storage', listener);
  return () => {
    window.removeEventListener('crf:auth-expired', listener);
    window.removeEventListener('storage', listener);
  };
}

// 一次性请求编号（128 位随机数，32 位小写十六进制）：正式留档生成与快速记录恢复共用，服务器按管理员去重并重放同一请求。
export function newRequestId() {
  return [...crypto.getRandomValues(new Uint8Array(16))].map((value) => value.toString(16).padStart(2, '0')).join('');
}

export const failureText = (failure) => failure?.message || '请求失败';
