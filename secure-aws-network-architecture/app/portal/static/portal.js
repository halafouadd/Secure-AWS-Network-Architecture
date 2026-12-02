// Sends the new request form to the API as JSON and shows the result.
document.getElementById("new-request").addEventListener("submit", async function (event) {
  event.preventDefault();
  const form = event.target;
  const message = document.getElementById("form-message");
  const body = {
    branch_id: Number(form.branch_id.value),
    title: form.title.value,
    priority: form.priority.value,
    description: form.description.value,
  };
  try {
    const response = await fetch("/api/requests", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    if (response.status === 201) {
      window.location.reload();
      return;
    }
    let text = "The request was not saved.";
    try {
      const data = await response.json();
      text = data.error.message + " (reference " + data.error.request_id + ")";
    } catch (e) { /* blocked at the edge: the answer is an HTML page, keep the default text */ }
    message.textContent = text;
    message.className = "error";
  } catch (e) {
    message.textContent = "Could not reach the server. Please try again.";
    message.className = "error";
  }
});
