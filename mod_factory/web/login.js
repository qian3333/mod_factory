const form = document.getElementById("login");
const input = document.getElementById("access");
const error = document.getElementById("login-error");
const submit = form.querySelector("button");

form.onsubmit = async event => {
  event.preventDefault();
  if (submit.disabled) return;
  submit.disabled = true;
  error.hidden = true;
  try {
    const response = await fetch("/api/login", {
      method:"POST", headers:{"Content-Type":"application/json","X-Workbench":"hosted"},
      body:JSON.stringify({code:input.value.trim()}), signal:AbortSignal.timeout(15000)
    });
    const data = await response.json();
    if (!response.ok) {
      error.textContent = data.error;
      error.hidden = false;
      input.focus();
      return;
    }
    history.replaceState(null,"","/");
    location.reload();
  } catch {
    error.textContent = "登录服务暂时不可用。请稍后重试。";
    error.hidden = false;
  } finally {
    input.value = "";
    submit.disabled = false;
  }
};
