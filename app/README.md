# Personal Assistant — Flutter client

Thin client for the assistant: chat with live SSE streaming (reasoning and tool activity shown under
each reply), conversation list, Memories screen, photo upload, context gauge. Runs as a PWA on iPhone;
the same code builds for Android and desktop. All AI logic lives in the agent, see the
[root README](../README.md) and [ARCHITECTURE.md](../ARCHITECTURE.md).

```bash
flutter analyze && flutter test
```
