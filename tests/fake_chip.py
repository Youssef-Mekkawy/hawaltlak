"""A pretend security chip with the behaviour that was measured on a real one."""
import ctypes


class FakeChip:
    def __init__(self, tries=32):
        self.keys, self.handles, self.left, self.count = {}, {}, tries, 0
        for name in dir(self):
            if name.startswith("do_"):
                setattr(self, "NCrypt" + name[3:], self._call(getattr(self, name)))

    @staticmethod
    def _call(f):
        class Function:
            def __call__(self, *a):
                return ctypes.c_int32(f(*a) or 0).value
        return Function()

    def _new(self, pointer, key):
        self.count += 1
        pointer._obj.value = self.count
        self.handles[self.count] = {"key": key, "pin": None}

    def do_OpenStorageProvider(self, p, name, flags):
        self._new(p, None)

    def do_CreatePersistedKey(self, provider, p, kind, name, spec, flags):
        self._new(p, name)

    def do_SetProperty(self, h, name, value, size, flags):
        if name == "PCP_USAGEAUTH":
            assert size == len(value) == 20
            self.handles[h.value]["pin"] = value

    def do_FinalizeKey(self, h, flags):
        self.keys[self.handles[h.value]["key"]] = self.handles[h.value]["pin"]

    def do_OpenKey(self, provider, p, name, spec, flags):
        if name not in self.keys:
            return 0x80090016
        self._new(p, name)

    def do_Encrypt(self, h, data, n, padding, out, room, size, flags):
        out[:n], size._obj.value = bytes(b ^ 90 for b in data), n

    def do_Decrypt(self, h, data, n, padding, out, room, size, flags):
        if self.left <= 0:
            return 0x80280921
        handle = self.handles[h.value]
        if handle["pin"] != self.keys[handle["key"]]:
            self.left -= 1
            return 0x80090010
        out[:n], size._obj.value = bytes(b ^ 90 for b in data), n

    def do_DeleteKey(self, h, flags):
        if flags:
            return 0x80090009  # the real one refuses any flag here
        del self.keys[self.handles[h.value]["key"]]

    def do_FreeObject(self, h):
        pass
