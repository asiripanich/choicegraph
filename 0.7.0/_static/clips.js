// The videos of "What's new": a click puts the player in the place of the picture, and only then is the file asked for.
document.addEventListener("click", (event) => {
  const link = event.target.closest(".cg-clip a[data-video]");
  if (!link || event.button || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
  event.preventDefault();
  document.querySelectorAll(".cg-clip video").forEach((other) => other.pause());
  const video = document.createElement("video");
  Object.assign(video, { controls: true, playsInline: true, autoplay: true, src: link.dataset.video, poster: link.querySelector("img").src });
  video.setAttribute("aria-label", link.getAttribute("aria-label").replace(/^Play the v/, "V"));
  link.closest(".cg-clip").classList.add("cg-playing");
  link.replaceWith(video);
  video.focus();
});
