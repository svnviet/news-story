"""Errors shared by the video publish services."""


class VideoNotReady(Exception):
    pass


class PublicationAlreadyExists(Exception):
    pass
