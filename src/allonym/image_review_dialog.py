"""Private local review GUI for the rendered page or image and transcript."""

from __future__ import annotations

import io
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from allonym.image_ocr import ImageReview
    from allonym.pdf_review import PdfReview


def confirm_image_review(review: ImageReview) -> bool:
    return _confirm_review(
        review.png, review.transcript, title="Allonym — Local image review",
        instruction="Compare the full image and transcript before preparing text.",
    )


def confirm_pdf_review(review: PdfReview) -> bool:
    title = "Allonym — Local PDF review"
    if review.page_count > 1:
        title += f" — Page {review.page_number} of {review.page_count}"
    return _confirm_review(
        review.png, review.transcript, title=title,
        instruction="Compare the full page and transcript before preparing text.",
        fit_screen=True,
    )


def confirm_pdf_scan_review(review: ImageReview) -> bool:
    from allonym.pdf_scan_ocr import PdfScanReview

    title = "Allonym — Local PDF scan review"
    if isinstance(review, PdfScanReview):
        title += f" — Page {review.page_number} of {review.page_count}"
    return _confirm_review(
        review.png,
        review.transcript,
        title=title,
        instruction="Check the whole scan against the transcript. Cancel if unsure.",
        fit_screen=True,
    )


def _pdf_review_geometry(screen_width: int, screen_height: int) -> str:
    """Place the PDF controls clear of the taskbar on smaller displays."""
    width = min(1000, max(1, screen_width - 24))
    height = min(640, max(1, screen_height - 104))
    left = max(0, (screen_width - width) // 2)
    top = max(0, (screen_height - height - 80) // 2)
    return f"{width}x{height}+{left}+{top}"


def _confirm_review(
    png: bytes, transcript: str, *, title: str, instruction: str,
    fit_screen: bool = False,
) -> bool:
    # Keep both Tk and Pillow out of imports/help for base installations.
    import tkinter as tk

    from PIL import Image, ImageTk

    root = tk.Tk()
    approved = False
    try:
        root.title(title)
        if fit_screen:
            root.geometry(_pdf_review_geometry(
                root.winfo_screenwidth(), root.winfo_screenheight(),
            ))
        else:
            root.geometry("1000x640")
        root.rowconfigure(1, weight=1)
        root.columnconfigure(0, weight=1)
        root.columnconfigure(1, weight=1)
        tk.Label(
            root, text=instruction
        ).grid(
            row=0,
            column=0,
            columnspan=2,
            pady=8,
        )

        panel = tk.Frame(root)
        panel.grid(row=1, column=0, sticky="nsew", padx=8)
        panel.rowconfigure(0, weight=1)
        panel.columnconfigure(0, weight=1)
        canvas = tk.Canvas(panel, width=465, height=510)
        ybar = tk.Scrollbar(panel, orient="vertical", command=canvas.yview)
        xbar = tk.Scrollbar(panel, orient="horizontal", command=canvas.xview)
        canvas.configure(yscrollcommand=ybar.set, xscrollcommand=xbar.set)
        canvas.grid(row=0, column=0, sticky="nsew")
        ybar.grid(row=0, column=1, sticky="ns")
        xbar.grid(row=1, column=0, sticky="ew")
        with Image.open(io.BytesIO(png), formats=["PNG"]) as image:
            photo = ImageTk.PhotoImage(image, master=root)
        canvas.create_image(0, 0, image=photo, anchor="nw")
        canvas.configure(scrollregion=(0, 0, photo.width(), photo.height()))

        transcript_panel = tk.Frame(root)
        transcript_panel.grid(row=1, column=1, sticky="nsew", padx=8)
        transcript_panel.rowconfigure(0, weight=1)
        transcript_panel.columnconfigure(0, weight=1)
        text = tk.Text(transcript_panel, width=52, wrap="word", exportselection=False)
        text.insert("1.0", transcript)
        text.configure(state="disabled")
        text_scroll = tk.Scrollbar(
            transcript_panel, orient="vertical", command=text.yview
        )
        text.configure(yscrollcommand=text_scroll.set)
        text.grid(row=0, column=0, sticky="nsew")
        text_scroll.grid(row=0, column=1, sticky="ns")

        def confirm() -> None:
            nonlocal approved
            approved = True
            root.quit()

        root.protocol("WM_DELETE_WINDOW", root.quit)
        tk.Button(root, text="Cancel", command=root.quit).grid(row=2, column=0, pady=8)
        tk.Button(
            root, text="Transcript verified — prepare text", command=confirm
        ).grid(
            row=2,
            column=1,
            pady=8,
        )
        root.mainloop()
    finally:
        root.destroy()
    return approved
