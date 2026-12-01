/** A server-approved result file; its location is supplied by the API boundary. */
export class Artifact {
  readonly name: string;
  readonly url: string;

  constructor({ name, url }: { name: string; url: string }) {
    this.name = name;
    this.url = url;
    Object.freeze(this);
  }

  isImage(): boolean {
    return /\.(png|jpe?g|webp)$/iu.test(this.name);
  }

  isVideo(): boolean {
    return /\.mp4$/iu.test(this.name);
  }

  isCarouselSlide(): boolean {
    return /^\d+\.png$/iu.test(this.name);
  }

  isArchive(): boolean {
    return /\.zip$/iu.test(this.name);
  }
}
