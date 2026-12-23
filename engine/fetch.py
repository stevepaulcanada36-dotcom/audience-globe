"""For a server that uses the built data in the repo: fetch the two things it lacks. No training, no PyTorch."""

from . import matching, signals

if __name__ == "__main__":
    signals.fetch_engine()
    print("embedding model ready:", matching.embed(["hello"]).shape)
