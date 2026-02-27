import numpy as np
from sentence_transformers import SentenceTransformer
import logging

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Constants
MODEL_NAME: str = "cl-nagoya/ruri-v3-130m"
EMBEDDING_DIM: int = 512  # Dimension for ruri-v3-130m

# ruri requires task-specific prefixes
DOC_PREFIX: str = "文章: "
QUERY_PREFIX: str = "検索クエリ: "

# Load the model globally to avoid reloading it on every call
try:
    model = SentenceTransformer(MODEL_NAME)
    logger.info(f"SentenceTransformer model '{MODEL_NAME}' loaded successfully.")
except Exception as e:
    logger.error(f"Failed to load SentenceTransformer model '{MODEL_NAME}': {e}")
    model = None


def get_embedding(text: str) -> np.ndarray:
    """
    Generates a document embedding for the given text.

    Splits the text into lines, prepends ruri's document prefix,
    encodes each line, and returns the mean of the embeddings.

    Args:
        text: The input string to embed (OCR text from screenshots).

    Returns:
        A numpy array (float32) of the mean embedding.
    """
    if model is None:
        logger.error("SentenceTransformer model is not loaded. Returning zero vector.")
        return np.zeros(EMBEDDING_DIM, dtype=np.float32)

    if not text or text.isspace():
        logger.warning("Input text is empty or whitespace. Returning zero vector.")
        return np.zeros(EMBEDDING_DIM, dtype=np.float32)

    sentences = [DOC_PREFIX + line for line in text.split("\n") if line.strip()]

    if not sentences:
        logger.warning("No non-empty lines found after splitting. Returning zero vector.")
        return np.zeros(EMBEDDING_DIM, dtype=np.float32)

    try:
        sentence_embeddings = model.encode(sentences)
        mean_embedding = np.mean(sentence_embeddings, axis=0, dtype=np.float32)
        return mean_embedding
    except Exception as e:
        logger.error(f"Error generating embedding: {e}")
        return np.zeros(EMBEDDING_DIM, dtype=np.float32)


def get_query_embedding(query: str) -> np.ndarray:
    """
    Generates a query embedding for search.

    Prepends ruri's query prefix before encoding.

    Args:
        query: The search query string.

    Returns:
        A numpy array (float32) of the query embedding.
    """
    if model is None:
        logger.error("SentenceTransformer model is not loaded. Returning zero vector.")
        return np.zeros(EMBEDDING_DIM, dtype=np.float32)

    if not query or query.isspace():
        return np.zeros(EMBEDDING_DIM, dtype=np.float32)

    try:
        embedding = model.encode([QUERY_PREFIX + query])[0]
        return np.asarray(embedding, dtype=np.float32)
    except Exception as e:
        logger.error(f"Error generating query embedding: {e}")
        return np.zeros(EMBEDDING_DIM, dtype=np.float32)


def cosine_similarity(a: np.ndarray, b: np.ndarray) -> float:
    """
    Calculates the cosine similarity between two numpy vectors.

    Args:
        a: The first numpy array.
        b: The second numpy array.

    Returns:
        The cosine similarity score (float between -1 and 1),
        or 0.0 if either vector has zero magnitude.
    """
    norm_a = np.linalg.norm(a)
    norm_b = np.linalg.norm(b)

    if norm_a == 0 or norm_b == 0:
        logger.warning("One or both vectors have zero magnitude. Returning 0 similarity.")
        return 0.0

    similarity = np.dot(a, b) / (norm_a * norm_b)
    return float(np.clip(similarity, -1.0, 1.0))
