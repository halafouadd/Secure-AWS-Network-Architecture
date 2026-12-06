// Shows the current UTC time so a user can report when a page was blocked.
document.getElementById("t").textContent = new Date().toISOString().replace("T", " ").slice(0, 19);
