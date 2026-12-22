export class FrameRenderer {
  private canvas: HTMLCanvasElement | null = null;
  private pending: ArrayBuffer | null = null;
  private decoding = false;

  attach(canvas: HTMLCanvasElement): void {
    this.canvas = canvas;
  }

  detach(): void {
    this.canvas = null;
  }

  push = (jpeg: ArrayBuffer): void => {
    this.pending = jpeg;
    if (!this.decoding) void this.drain();
  };

  clear(): void {
    this.pending = null;
    const canvas = this.canvas;
    canvas?.getContext("2d")?.clearRect(0, 0, canvas.width, canvas.height);
  }

  private async drain(): Promise<void> {
    this.decoding = true;
    try {
      while (this.pending) {
        const data = this.pending;
        this.pending = null;
        try {
          const bitmap = await createImageBitmap(
            new Blob([data], { type: "image/jpeg" }),
          );
          this.draw(bitmap);
        } catch {
          // A corrupt frame: skip it and wait for the next one.
        }
      }
    } finally {
      this.decoding = false;
    }
  }

  private draw(bitmap: ImageBitmap): void {
    const canvas = this.canvas;
    const context = canvas?.getContext("2d");
    if (!canvas || !context) {
      bitmap.close();
      return;
    }
    if (canvas.width !== bitmap.width || canvas.height !== bitmap.height) {
      canvas.width = bitmap.width;
      canvas.height = bitmap.height;
    }
    context.drawImage(bitmap, 0, 0);
    bitmap.close();
  }
}
