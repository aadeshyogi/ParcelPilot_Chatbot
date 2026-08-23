# documents.py
# This file reads the PDF documents (policies, SOP, agreements) and lets us
# search inside them using TF-IDF (basically keyword based search).
#
# I did not use embeddings / vector db here because we only have 6 small pdfs.
# TF-IDF from sklearn is enough and doesn't need any extra API calls.

import os
import re
import streamlit as st
from pypdf import PdfReader
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

DATA_FOLDER = os.path.join(os.path.dirname(__file__), "data")

# I manually noted down info about each pdf file - is it current or old,
# what type of doc it is, and which account it belongs to (for agreements)
DOC_INFO = {
    "01_Support_Policy_v3_CURRENT.pdf": {
        "type": "support_policy",
        "status": "CURRENT",
        "title": "Support Policy v3",
        "account_id": None,   # None = everyone can see this
    },
    "02_Support_Policy_v2_DEPRECATED.pdf": {
        "type": "support_policy",
        "status": "DEPRECATED",
        "title": "Support Policy v2 (OLD)",
        "account_id": None,
    },
    "03_Cancellation_and_Service_Credit_SOP_v4.pdf": {
        "type": "sop",
        "status": "CURRENT",
        "title": "Cancellation & Service Credit SOP",
        "account_id": None,
    },
    "04_Product_Operations_Guide_and_Known_Issues.pdf": {
        "type": "product_doc",
        "status": "CURRENT",
        "title": "Product Ops Guide & Known Issues",
        "account_id": None,
    },
    "05_Northstar_Logistics_Enterprise_Agreement.pdf": {
        "type": "customer_agreement",
        "status": "CURRENT",
        "title": "Northstar Logistics Agreement",
        "account_id": "ACCT-001",
    },
    "06_LumenWorks_Service_Agreement.pdf": {
        "type": "customer_agreement",
        "status": "CURRENT",
        "title": "LumenWorks Agreement",
        "account_id": "ACCT-002",
    },
}


def extract_text_from_pdf(path):
    reader = PdfReader(path)
    full_text = ""
    for page in reader.pages:
        text = page.extract_text()
        if text:
            full_text += text + "\n"
    return full_text


def clean_text(text):
    # the pdf text extraction gives weird line breaks (almost every word
    # on new line), so just squashing everything to single spaces
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def split_into_chunks(text):
    # splitting the document text on numbered headings like "1. xyz" "2. abc"
    # so each chunk is roughly one policy section instead of random cut
    text = clean_text(text)
    pieces = re.split(r"(?=(?<!\d)\d\.\s+[A-Z])", text)
    pieces = [p.strip() for p in pieces if p.strip() != ""]
    if len(pieces) == 0:
        pieces = [text]
    return pieces


def load_all_chunks():
    all_chunks = []
    chunk_counter = 0
    for filename, info in DOC_INFO.items():
        filepath = os.path.join(DATA_FOLDER, filename)
        raw_text = extract_text_from_pdf(filepath)
        chunks = split_into_chunks(raw_text)

        for c in chunks:
            # try to grab a section title from the heading
            match = re.match(r"\d\.\s+([^.]{3,60})", c)
            if match:
                section_title = match.group(1).strip()
            else:
                section_title = info["title"]

            chunk_data = {
                "id": chunk_counter,
                "file": filename,
                "title": info["title"],
                "type": info["type"],
                "status": info["status"],
                "account_id": info["account_id"],
                "section": section_title,
                "text": c,
            }
            all_chunks.append(chunk_data)
            chunk_counter += 1

    return all_chunks


class DocSearch:
    def __init__(self):
        self.chunks = load_all_chunks()
        texts = [c["text"] for c in self.chunks]
        self.vectorizer = TfidfVectorizer(stop_words="english")
        self.matrix = self.vectorizer.fit_transform(texts)

    def search(self, query, my_account_id, top_k=5):
        """
        Search the documents. Only returns chunks that this account is
        allowed to see - i.e customer agreements of OTHER accounts get
        filtered out here. This is important for privacy!
        """
        query_vector = self.vectorizer.transform([query])
        scores = cosine_similarity(query_vector, self.matrix)[0]

        filtered_results = []
        for chunk, score in zip(self.chunks, scores):
            # skip if this chunk belongs to a different customer's agreement
            if chunk["account_id"] is not None and chunk["account_id"] != my_account_id:
                continue
            filtered_results.append((score, chunk))

        # sort by score, highest first
        filtered_results.sort(key=lambda x: x[0], reverse=True)
        top_results = filtered_results[:top_k]

        output = []
        for score, chunk in top_results:
            output.append({
                "source_file": chunk["file"],
                "title": chunk["title"],
                "doc_type": chunk["type"],
                "status": chunk["status"],
                "section": chunk["section"],
                "text": chunk["text"],
                "score": round(float(score), 3),
            })
        return output


@st.cache_resource
def get_doc_search():
    return DocSearch()
