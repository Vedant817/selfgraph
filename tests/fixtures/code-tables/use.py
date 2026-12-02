from models import Account as A
from models import Entry, Plain, Shadow


def read():
    A.query.all()
    Shadow.objects.all()
    Entry.objects.filter(active=True)
    A.query.update(active=True)
    Entry.objects.create()
    entry = Entry()
    entry.save()
    entry.destroy()
    entry.objects.filter(active=True)
    Entry.objects.delete()
    Plain().save()
    A.query.unknown()


def shadow(A, Entry, unknown):
    A.query.all()
    Entry.objects.create()
    unknown.save()
