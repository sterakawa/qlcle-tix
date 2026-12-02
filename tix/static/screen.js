const upload = document.querySelector("#upload");
if (upload) {
  const button = upload.querySelector("button");
  const status = document.querySelector("#upload-status");
  upload.addEventListener("submit", () => {
    button.disabled = true;
    status.textContent = "写真を登録しています…";
  });
  window.addEventListener("pageshow", () => {
    button.disabled = false;
    status.textContent = "";
  });
}

for (const form of document.querySelectorAll(".revoke")) {
  form.addEventListener("submit", event => {
    if (!window.confirm("チケットを失効し、写真とコメントを削除しますか？")) {
      event.preventDefault();
    }
  });
}

const comment = document.querySelector("#comment");
if (comment) {
  const poll = async () => {
    try {
      const response = await fetch(comment.dataset.url, {cache: "no-store"});
      if ([403, 404, 410].includes(response.status)) {
        window.location.reload();
        return;
      }
      if (response.ok) {
        const result = await response.json();
        if (result.state === "ready") {
          comment.textContent = result.body;
          return;
        }
        if (result.state === "failed" || result.state === "disabled") {
          comment.textContent = "コメントを生成できませんでした。";
          return;
        }
      }
    } catch {
      // The photos remain usable while the status request is retried.
    }
    window.setTimeout(poll, 5000);
  };
  window.setTimeout(poll, 3000);
}
