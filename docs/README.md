# Documentation

Project documentation for ProfPilot AI, such as architecture notes, design decisions, and diagrams.

- [PowerPoint Agent](powerpoint-agent.md) covers the presentation studio, DeckSpec, generation, deployment, API and verification.
- [PowerPoint evaluation protocol](research/powerpoint-evaluation.md) defines the FYP comparisons and scoring.
- [Assessment Agent](assessment-agent.md): the AI workflow from setup to exported exam, the models and where each is used, voice (Set up with AI and Build with AI), the data model, security, the API, and how it is tested
- [Assessment setup](assessment-setup.md): the assessment setup flow, the draft model, uploaded files and the private Storage bucket, and how to test it
- [Authentication and data security](authentication.md): how sign-up and login work, how each professor's data is kept private, and how the FastAPI backend verifies professors
- [Exam generation quality and cost](research/exam-generation-quality-and-cost.md): what the research literature says about the quality of AI-written exam questions, how to measure it, and how to lower AI cost, with prioritized recommendations for ProfPilot

Setup instructions are in the main [README](../README.md).
