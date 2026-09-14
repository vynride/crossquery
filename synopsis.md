# MULTIMODAL CROSS-DATABASE ADAPTOR WITH NATURAL LANGUAGE QUERYING

**RAMDEOBABA UNIVERSITY** — Department of Computer Science and Engineering
**PROJECT SYNOPSIS** — Session: 2026 | Semester: V | Programme: IDEA Lab

**Submitted by:** Adarsh Jha (12, A2) · Vivian Richard Demello (31, A2) · Anuj Lulu (33, A2) · Shardul Pathak (44, A2)
**Under the Guidance of:** Dr. M. B. Chandak, Dean Academics, Ramdeobaba University
**Date:** [DD / MM / YYYY]

---

## 1. Background and Motivation

Modern organizations rarely keep their information in one place. Structured records live in relational databases such as Oracle and PostgreSQL, flexible semi-structured data in document stores such as MongoDB, and unstructured content (images, audio, video, and scanned documents) in object stores such as MinIO. Each system has its own data model, query language, and access mechanism, so information about a single real-world entity, such as a customer, a patient, or an insurance claim, ends up fragmented across silos.

Answering a question that spans these systems today requires a developer who knows every schema, writes queries in several different languages, retrieves media separately, and manually assembles the results. The process is slow, error-prone, and inaccessible to non-technical users. Classical federated engines and polystores address parts of the problem for structured sources, but they do not understand natural language and cannot search unstructured multimodal content by meaning.

Two recent advances make a better approach feasible. Reasoning-capable large language models (LLMs) such as GPT-5.6 can translate a natural-language request into a structured, machine-verifiable query plan instead of opaque ad-hoc queries. Multimodal embedding models such as CLIP map text and images (and, via transcription, audio and video) into a shared semantic space, enabling content to be retrieved by meaning rather than by exact keywords. Combining these with a unified connector layer allows one adaptor to interpret a plain-English question, plan and execute queries across heterogeneous stores, semantically retrieve related media, and compile everything into a single coherent answer. This project designs, builds, and evaluates such a multimodal cross-database adaptor.

## 2. Problem Statement

No unified system currently lets a user pose one natural-language query and receive a consolidated answer assembled from several independently managed databases of different kinds. Federated SQL engines assume structured, relational sources; text-to-SQL systems target a single database; vector databases provide semantic search but no federation. In practice, a cross-database question, for example "compile the complete case file for insurance claim CL-2024-18342, including the policyholder's policy and payment history, all adjuster notes and correspondence, and the accident photos, dashcam footage, and recorded statements", requires manual schema discovery, separate queries in SQL, the MongoDB query language, and object-store APIs, identity resolution across mismatched schemas, and manual assembly of tables, text, and media into a report.

This project addresses the following problem: given connected heterogeneous stores (Oracle, PostgreSQL, MongoDB, MinIO) and a natural-language request, automatically identify the relevant sources, generate a validated cross-database execution plan, execute structured queries together with semantic multimodal retrieval, and fuse the results into a single formatted, source-attributed output, safely (read-only) and without requiring the user to know any schema or query language.

## 3. Objectives

- To design a unified adaptor layer that connects relational (Oracle, PostgreSQL), document (MongoDB), and object (MinIO) stores through a single dashboard.
- To build automatic schema introspection that produces a unified metadata catalog, using embeddings for cross-database schema matching and entity linking.
- To develop a natural-language query interface in which an LLM (GPT-5.6 or a comparable reasoning-capable model) generates a structured execution plan that is validated and executed by a deterministic, read-only execution engine.
- To enable semantic multimodal retrieval over images, audio, video, and documents using CLIP-style and sentence-transformer embeddings stored in pgvector.
- To fuse structured and unstructured results into a single, well-formatted, source-attributed answer.
- To evaluate plan correctness, retrieval quality, and end-to-end latency against manually written multi-database baselines.

## 4. Literature Review and Research Gap

Related work falls into three threads. Polystore systems such as BigDAWG [1] demonstrated unified querying over multiple storage engines, but queries must be written in island-specific languages and unstructured media are not semantically searchable. Natural-language interfaces to databases have advanced rapidly: the Spider benchmark [2] established cross-domain text-to-SQL, and LLM-based methods such as DIN-SQL [3] approach expert-level SQL generation through decomposition and self-correction; these systems, however, target a single relational database. A third, very recent thread applies LLMs to multimodal data processing. CAESURA [4] uses an LLM to translate natural-language questions into multi-modal query plans over one system's tables, texts, and images. ThalamusDB [5] answers SQL queries containing natural-language predicates on visual, audio, and text data using zero-shot models. LOTUS [6] formalizes semantic operators for LLM-based processing over structured and unstructured data. On the representation side, CLIP [7] provides joint text–image embeddings that enable cross-modal semantic search, and vector data systems such as Milvus [8] make embedding retrieval efficient at scale; retrieval-augmented generation [9] grounds LLM outputs in retrieved evidence.

| Sr. No. | Author(s) & Year | Title / Focus | Methodology / Key Contribution | Limitation / Gap |
|---|---|---|---|---|
| 1 | Duggan et al., 2015 | BigDAWG polystore system | "Islands of information" federating multiple storage engines; cross-engine query dispatch | No natural-language interface; no semantic or multimodal search |
| 2 | Yu et al., 2018 | Spider text-to-SQL benchmark | Large cross-domain NL-to-SQL dataset enabling generalizable semantic parsers | Single relational database; structured data only |
| 3 | Pourreza & Rafiei, 2023 | DIN-SQL | Decomposed in-context learning with self-correction for LLM text-to-SQL | Single database; no cross-store planning; no media |
| 4 | Urban & Binnig, 2024 | CAESURA | LLM translates natural language into multi-modal query plans (relational operators + UDFs) | Single system; no federation across independently managed stores |
| 5 | Jo & Trummer, 2024 | ThalamusDB | Approximate processing of SQL with natural-language predicates on image/audio/text | Input is SQL, not natural language; single system; approximate answers |
| 6 | Patel et al., 2025 | LOTUS semantic operators | Declarative semantic operators with accuracy guarantees and 1000× optimizations | Programming-model interface; no federated heterogeneous stores |

**Research Gap:** No existing system simultaneously offers (i) federation across independently managed relational, document, and object stores, (ii) a natural-language interface compiled into validated, deterministic, read-only cross-database execution plans, and (iii) embedding-based semantic retrieval across text, images, audio, and video, fused into one formatted, source-attributed answer. The proposed adaptor targets precisely this combination.

## 5. Proposed Methodology / Plan of Work

The system is organized as seven cooperating modules (Fig. 1).

**(1) Connector layer.** Standard drivers (python-oracledb, psycopg, PyMongo, MinIO SDK) are wrapped behind a common adaptor interface that exposes each store's schema, capabilities, and read-only query execution.

**(2) Schema introspection and unified catalog.** On connection, the system crawls tables, collections, and buckets and records their structure in a metadata catalog (PostgreSQL). Schema-element names and sampled values are embedded with a sentence-transformer so that semantically equivalent fields across stores (e.g., `customers.email` vs. `users.emailAddress`) are matched automatically.

**(3) Multimodal indexing pipeline.** Background workers (Redis queue) embed MinIO objects: CLIP embeddings for images and video keyframes, Whisper transcription followed by text embeddings for audio, and sentence embeddings for documents. Vectors are stored in pgvector with references to their source objects.

**(4) LLM query planner.** The user's natural-language request, together with the relevant catalog slice, is given to GPT-5.6 (or a comparable reasoning-capable LLM), which returns a structured JSON execution plan: per-store sub-queries, semantic search steps, join keys, and fusion instructions. The LLM never accesses the databases directly.

**(5) Validation and deterministic execution.** The plan is checked against the catalog (existence of fields, type compatibility, read-only operations only) and then executed by a deterministic engine that runs sub-queries, performs cross-store joins and entity resolution, and collects media references.

**(6) Result fusion and presentation.** Structured rows, documents, and retrieved media are compiled into a single formatted, source-attributed report shown in a Next.js dashboard, alongside a React Flow visualization of the executed plan.

**(7) Evaluation.** A synthetic organizational dataset is distributed across the four stores with ground-truth answers for a suite of natural-language queries; we measure plan correctness, retrieval precision/recall, and end-to-end latency against manually written baselines.

![Fig. 1. Workflow of the proposed multimodal cross-database adaptor.](fig1_architecture.png)

## 6. Technology, Tools and Platforms

Languages and frameworks: Python (FastAPI, SQLAlchemy, Pydantic) and TypeScript (Next.js, React, Tailwind CSS, React Flow). Data systems: Oracle XE, PostgreSQL with pgvector, MongoDB, MinIO, and Redis. AI: GPT-5.6 API (or a comparable reasoning-capable LLM) with structured outputs; OpenCLIP and Sentence-Transformers embeddings; Whisper for audio transcription. Platforms: Docker and Docker Compose on Linux; Git/GitHub. Dataset: a synthetic multi-store organizational dataset with public-domain image, audio, and video samples.

## 7. Expected Outcomes, Deliverables and Functional Specifications

The project will deliver a working prototype in which a user connects Oracle, PostgreSQL, MongoDB, and MinIO through one dashboard, asks a question in plain English, and receives a compiled report containing the matching records, documents, images, and audio/video assets with source attribution. Functionally, the system will: automatically build a unified schema catalog; generate validated, read-only JSON execution plans; run per-store sub-queries with semantic top-k multimodal retrieval; and fuse results with entity resolution. Deliverables: source code, a Docker Compose environment, the evaluation dataset and query suite, an evaluation report (correctness, retrieval quality, latency), and project documentation.

## 8. Project Scope

In scope: the four named stores (Oracle, PostgreSQL, MongoDB, MinIO); English natural-language queries; read-only retrieval, semantic multimodal search, and cross-store result fusion; single-node Docker deployment on a synthetic dataset. Out of scope (future work): write/update operations; AI-assisted query and index optimization (planned as a later extension); additional database connectors; non-English queries; and production-grade security hardening beyond read-only credentials and plan validation. The approach applies generally to any organization whose data spans relational, document, and object stores; the insurance-claims scenario is used only as a running example.

## 9. Project Timeline

The 12-week plan below allocates two weeks each to the study and design phases, five weeks to iterative implementation of the connector, catalog, planner, and execution modules, and three weeks to testing, evaluation, and documentation. Each phase ends with a demonstrable milestone reviewed with the guide.

| Phase | Duration | Milestone / Deliverable |
|---|---|---|
| Literature review & requirement analysis | Week 1 – 2 | Requirement specification; dataset design; finalized connector list |
| Design & methodology finalisation | Week 3 – 4 | Architecture; catalog schema; execution-plan JSON specification |
| Implementation/development | Week 5 – 9 | Connectors, catalog, indexing pipeline, planner, executor, dashboard |
| Testing & evaluation | Week 10 – 11 | Query-suite results; metrics report; baseline comparison |
| Documentation & final submission | Week 12 | Final report, demonstration, and synopsis/report submission |

## 10. References

[1] J. Duggan, A. J. Elmore, M. Stonebraker, M. Balazinska, B. Howe, J. Kepner, S. Madden, D. Maier, T. Mattson, and S. Zdonik, "The BigDAWG polystore system," *ACM SIGMOD Record*, vol. 44, no. 2, pp. 11–16, 2015.
[2] T. Yu et al., "Spider: A large-scale human-labeled dataset for complex and cross-domain semantic parsing and text-to-SQL task," in *Proc. EMNLP*, 2018, pp. 3911–3921.
[3] M. Pourreza and D. Rafiei, "DIN-SQL: Decomposed in-context learning of text-to-SQL with self-correction," in *Proc. NeurIPS*, 2023.
[4] M. Urban and C. Binnig, "CAESURA: Language models as multi-modal query planners," in *Proc. 14th Conf. Innovative Data Systems Research (CIDR)*, 2024.
[5] S. Jo and I. Trummer, "ThalamusDB: Approximate query processing on multi-modal data," *Proc. ACM Management of Data (SIGMOD)*, vol. 2, no. 3, 2024.
[6] L. Patel, S. Jha, M. Pan, H. Gupta, P. Asawa, C. Guestrin, and M. Zaharia, "Semantic operators and their optimization: Enabling LLM-based data processing with accuracy guarantees in LOTUS," *Proc. VLDB Endowment*, vol. 18, 2025.
[7] A. Radford et al., "Learning transferable visual models from natural language supervision," in *Proc. ICML*, 2021, pp. 8748–8763.
[8] J. Wang et al., "Milvus: A purpose-built vector data management system," in *Proc. ACM SIGMOD*, 2021, pp. 2614–2627.
[9] P. Lewis et al., "Retrieval-augmented generation for knowledge-intensive NLP tasks," in *Proc. NeurIPS*, vol. 33, 2020, pp. 9459–9474.
[10] N. Reimers and I. Gurevych, "Sentence-BERT: Sentence embeddings using Siamese BERT-networks," in *Proc. EMNLP-IJCNLP*, 2019, pp. 3982–3992.

---

**Group Member Details**

| Roll No. | Name and Signature of Student |
|---|---|
| 12 | Adarsh Jha |
| 31 | Vivian Richard Demello |
| 33 | Anuj Lulu |
| 44 | Shardul Pathak |

Approved by: (Name of Guide and Signature) · Project Co-Coordinator · Project Coordinator · Associate Head of Department · Dean CSE
