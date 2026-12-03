const upload = document.querySelector("#upload");
if (upload) {
  const button = upload.querySelector("button");
  const input = upload.querySelector('input[type="file"]');
  const status = document.querySelector("#upload-status");
  const preview = document.querySelector("#upload-preview");
  const count = document.querySelector("#upload-count");
  const photos = document.querySelector("#upload-photos");
  const limit = Number(upload.dataset.maxPhotos);
  let previewUrls = [];

  function renderSelection() {
    for (const url of previewUrls) {
      URL.revokeObjectURL(url);
    }
    previewUrls = [];
    photos.replaceChildren();

    const files = Array.from(input.files);
    preview.hidden = files.length === 0;
    const tooMany = files.length > limit;
    count.textContent = tooMany
      ? `${files.length}枚選択中。最大${limit}枚まで選び直してください。`
      : `${files.length}枚選択中`;
    button.disabled = files.length === 0 || tooMany;

    for (const [index, file] of files.slice(0, limit).entries()) {
      const item = document.createElement("li");
      const image = document.createElement("img");
      const label = document.createElement("span");
      const fallback = document.createElement("small");
      label.textContent = `${index + 1}. ${file.name}`;
      image.alt = "";
      fallback.textContent = "プレビューを表示できません";
      fallback.hidden = true;
      image.addEventListener("error", () => {
        image.hidden = true;
        fallback.hidden = false;
      }, {once: true});
      const url = URL.createObjectURL(file);
      previewUrls.push(url);
      image.src = url;
      item.append(image, fallback, label);
      photos.append(item);
    }
  }

  input.addEventListener("change", renderSelection);
  upload.addEventListener("submit", () => {
    button.disabled = true;
    status.textContent = "写真を登録しています…";
  });
  window.addEventListener("pageshow", () => {
    status.textContent = "";
    renderSelection();
  });
  renderSelection();
}

for (const form of document.querySelectorAll(".revoke")) {
  form.addEventListener("submit", event => {
    if (!window.confirm("チケットを失効し、写真とコメントを削除しますか？")) {
      event.preventDefault();
    }
  });
}

for (const button of document.querySelectorAll("[data-save-photo]")) {
  if (typeof navigator.share !== "function" || typeof navigator.canShare !== "function") {
    break;
  }

  const filename = button.dataset.filename;
  const status = button.parentElement.querySelector("[data-save-status]");
  if (!navigator.canShare({files: [new File([], filename, {type: "image/jpeg"})]})) {
    continue;
  }

  let file;
  function showStatus(message) {
    status.textContent = message;
    status.hidden = !message;
  }

  button.hidden = false;
  button.addEventListener("click", async () => {
    const alreadyLoaded = Boolean(file);
    button.disabled = true;
    showStatus("");
    try {
      if (!file) {
        const response = await fetch(button.dataset.savePhoto, {cache: "no-store"});
        if (!response.ok || !response.headers.get("content-type")?.startsWith("image/jpeg")) {
          throw new Error("Photo is unavailable");
        }
        file = new File([await response.blob()], filename, {type: "image/jpeg"});
        if (navigator.userActivation?.isActive === false) {
          showStatus("写真を用意しました。もう一度「写真に保存」を押してください。");
          return;
        }
      }
      await navigator.share({files: [file]});
    } catch (error) {
      if (error.name === "NotAllowedError" && file && !alreadyLoaded) {
        showStatus("もう一度「写真に保存」を押してください。");
      } else if (error.name !== "AbortError") {
        showStatus("「写真を開く」から画像を長押しして保存してください。");
      }
    } finally {
      button.disabled = false;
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
