// Taille (px) des images importées : lue une fois par adresse, pour poser un logo à son format ou le rogner.
const sizes = new Map<string, Promise<number[]>>();

export function imageSize(url: string): Promise<number[]> {
  let p = sizes.get(url);
  if (!p) {
    p = new Promise<number[]>((resolve, reject) => {
      const img = new Image();
      img.crossOrigin = "anonymous";
      img.onload = () => (img.naturalWidth ? resolve([img.naturalWidth, img.naturalHeight]) : reject(new Error("image vide")));
      img.onerror = () => reject(new Error("image illisible"));
      img.src = url;
    });
    p.catch(() => sizes.delete(url));   // un échec (réseau) pourra être retenté
    sizes.set(url, p);
  }
  return p;
}
