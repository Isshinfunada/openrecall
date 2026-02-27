import sys
import logging
import numpy as np

logger = logging.getLogger(__name__)

if sys.platform == "darwin":
    # macOS: Use Apple Vision framework for Japanese + English OCR
    import Vision
    import Quartz
    from Foundation import NSDictionary

    def extract_text_from_image(image: np.ndarray) -> str:
        """Extract text from a screenshot using Apple Vision framework.

        Args:
            image: NumPy array (RGB, HxWx3).

        Returns:
            Extracted text with newlines between recognized lines.
        """
        try:
            # RGB -> RGBA
            if image.ndim == 3 and image.shape[2] == 3:
                alpha = np.full((*image.shape[:2], 1), 255, dtype=np.uint8)
                image = np.concatenate([image, alpha], axis=-1)

            h, w, _ = image.shape
            image = np.ascontiguousarray(image)
            raw = image.tobytes()

            color_space = Quartz.CGColorSpaceCreateDeviceRGB()
            provider = Quartz.CGDataProviderCreateWithData(
                None, raw, len(raw), None
            )
            cg_image = Quartz.CGImageCreate(
                w, h, 8, 32, w * 4,
                color_space,
                Quartz.kCGImageAlphaPremultipliedLast,
                provider, None, False,
                Quartz.kCGRenderingIntentDefault,
            )
            ci_image = Quartz.CIImage.imageWithCGImage_(cg_image)

            handler = (
                Vision.VNImageRequestHandler.alloc()
                .initWithCIImage_options_(ci_image, NSDictionary.dictionary())
            )
            request = Vision.VNRecognizeTextRequest.alloc().init()
            request.setRecognitionLanguages_(["ja-JP", "en-US"])
            request.setRecognitionLevel_(0)  # 0 = accurate (required for Japanese)
            request.setUsesLanguageCorrection_(True)

            success, error = handler.performRequests_error_([request], None)
            if not success:
                logger.error(f"Apple Vision OCR failed: {error}")
                return ""

            lines = []
            for observation in request.results():
                candidate = observation.topCandidates_(1)[0]
                lines.append(candidate.string())

            return "\n".join(lines) + "\n"

        except Exception as e:
            logger.error(f"Apple Vision OCR error: {e}", exc_info=True)
            return ""

else:
    # Non-macOS: fallback to doctr (Latin only)
    from doctr.models import ocr_predictor

    ocr = ocr_predictor(
        pretrained=True,
        det_arch="db_mobilenet_v3_large",
        reco_arch="crnn_mobilenet_v3_large",
    )

    def extract_text_from_image(image: np.ndarray) -> str:
        result = ocr([image])
        text = ""
        for page in result.pages:
            for block in page.blocks:
                for line in block.lines:
                    for word in line.words:
                        text += word.value + " "
                    text += "\n"
                text += "\n"
        return text
