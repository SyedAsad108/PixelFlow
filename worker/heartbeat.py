"""Keep one SQS receipt and its current record's DynamoDB lease alive together."""

from threading import Event, Lock, Thread

from .database import Claim, JobStore


class Heartbeat:
    def __init__(self, jobs: JobStore, sqs, url: str, handle: str, visibility: int):
        self.jobs = jobs
        self.sqs = sqs
        self.url = url
        self.handle = handle
        self.visibility = visibility
        self.claim: Claim | None = None
        self.error: Exception | None = None
        self.lock = Lock()
        self.stop = Event()
        self.thread = Thread(target=self._run, daemon=True)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *_):
        self.stop.set()
        self.thread.join()

    def _run(self):
        while not self.stop.wait(self.jobs.lease_seconds / 3):
            try:
                self.beat()
            except Exception as exc:
                self.error = exc
                return

    def beat(self):
        self.sqs.change_message_visibility(QueueUrl=self.url, ReceiptHandle=self.handle,
                                           VisibilityTimeout=self.visibility)
        with self.lock:
            if self.claim:
                self.jobs.renew(self.claim)

    def check(self):
        if self.error:
            raise self.error

    def track(self, claim):
        with self.lock:
            self.claim = claim
