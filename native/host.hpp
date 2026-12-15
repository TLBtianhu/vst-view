#pragma once
#include "pluginterfaces/base/ibstream.h"
#include "pluginterfaces/gui/iplugview.h"
#include "pluginterfaces/vst/ivsteditcontroller.h"
#include "pluginterfaces/vst/ivsthostapplication.h"
#include "pluginterfaces/vst/ivstmessage.h"
#include "pluginterfaces/vst/ivstaudioprocessor.h"
#include <atomic>
#include <map>
#include <string>
#include <vector>
#include <variant>
#include <cstring>
#include <algorithm>

namespace vstview {
using namespace Steinberg;
using namespace Steinberg::Vst;
inline bool same(const TUID a, const TUID b) { return !memcmp(a, b, 16); }

// Only one interface per host object. Match raw SDK IDs, independent of SDK libraries.
template <typename I, const TUID &IID> class Ref : public I {
    std::atomic<uint32> refs{1};

  public:
    virtual ~Ref() = default;
    uint32 addRef() override { return ++refs; }
    uint32 release() override {
        uint32 n = --refs;
        if (!n)
            delete this;
        return n;
    }
    tresult queryInterface(const TUID id, void **out) override {
        if (!out)
            return kInvalidArgument;
        *out = nullptr;
        if (!same(id, IID) && !same(id, FUnknown_iid))
            return kNoInterface;
        *out = static_cast<I *>(this);
        addRef();
        return kResultOk;
    }
};

class Stream final : public Ref<IBStream, IBStream_iid> {
    const uint8_t *data;
    int64 size, pos = 0;

  public:
    // Backing storage is retained for the lifetime of a render.
    Stream(const void *p, int64 n) : data((const uint8_t *)p), size(n) {}
    tresult read(void *dst, int32 n, int32 *actual) override {
        if (actual)
            *actual = 0;
        if (n < 0 || (!dst && n))
            return kInvalidArgument;
        int32 take = (int32)std::min<int64>(size - pos, n);
        if (take)
            memcpy(dst, data + pos, take);
        pos += take;
        if (actual)
            *actual = take;
        return take == n ? kResultOk : kResultFalse;
    }
    tresult write(void *, int32, int32 *n) override {
        if (n)
            *n = 0;
        return kNotImplemented;
    }
    tresult seek(int64 offset, int32 mode, int64 *actual) override {
        if (mode < 0 || mode > 2)
            return kInvalidArgument;
        int64 base = mode == kIBSeekCur ? pos : (mode == kIBSeekEnd ? size : 0);
        if (offset < -base || offset > size - base)
            return kInvalidArgument;
        pos = base + offset;
        if (actual)
            *actual = pos;
        return kResultOk;
    }
    tresult tell(int64 *p) override {
        if (!p)
            return kInvalidArgument;
        *p = pos;
        return kResultOk;
    }
};

class Attr final : public Ref<IAttributeList, IAttributeList_iid> {
    using Text = std::basic_string<TChar>;
    using Bytes = std::vector<uint8_t>;
    std::map<std::string, std::variant<int64, double, Text, Bytes>> fields;
    template <typename T> const T *get(AttrID id) {
        auto i = fields.find(id);
        return i == fields.end() ? nullptr : std::get_if<T>(&i->second);
    }

  public:
    tresult setInt(AttrID k, int64 v) override {
        fields[k] = v;
        return kResultOk;
    }
    tresult getInt(AttrID k, int64 &v) override {
        auto p = get<int64>(k);
        if (!p)
            return kResultFalse;
        v = *p;
        return kResultOk;
    }
    tresult setFloat(AttrID k, double v) override {
        fields[k] = v;
        return kResultOk;
    }
    tresult getFloat(AttrID k, double &v) override {
        auto p = get<double>(k);
        if (!p)
            return kResultFalse;
        v = *p;
        return kResultOk;
    }
    tresult setString(AttrID k, const TChar *s) override {
        fields[k] = Text(s);
        return kResultOk;
    }
    tresult getString(AttrID k, TChar *s, uint32 n) override {
        auto p = get<Text>(k);
        if (!p || !s || n < sizeof(TChar))
            return kResultFalse;
        auto len = std::min<size_t>(p->size(), n / sizeof(TChar) - 1);
        memcpy(s, p->data(), len * sizeof(TChar));
        s[len] = 0;
        return kResultOk;
    }
    tresult setBinary(AttrID k, const void *src, uint32 n) override {
        Bytes b(n);
        if (n)
            memcpy(b.data(), src, n);
        fields[k] = std::move(b);
        return kResultOk;
    }
    tresult getBinary(AttrID k, const void *&src, uint32 &n) override {
        auto p = get<Bytes>(k);
        if (!p)
            return kResultFalse;
        src = p->data();
        n = (uint32)p->size();
        return kResultOk;
    }
};
class Message final : public Ref<IMessage, IMessage_iid> {
    std::string id;
    Attr *attr = new Attr;

  public:
    ~Message() { attr->release(); }
    FIDString getMessageID() override { return id.c_str(); }
    void setMessageID(FIDString s) override { id = s ? s : ""; }
    IAttributeList *getAttributes() override { return attr; }
};
class Host final : public Ref<IHostApplication, IHostApplication_iid> {
  public:
    tresult getName(String128 name) override {
        const char16_t n[] = u"VST View";
        memcpy(name, n, sizeof(n));
        return kResultOk;
    }
    tresult createInstance(TUID cls, TUID iid, void **out) override {
        *out = nullptr;
        if (same(cls, IMessage_iid) && same(iid, IMessage_iid))
            *out = static_cast<IMessage *>(new Message);
        if (same(cls, IAttributeList_iid) && same(iid, IAttributeList_iid))
            *out = static_cast<IAttributeList *>(new Attr);
        return *out ? kResultOk : kNoInterface;
    }
};
class Handler final : public Ref<IComponentHandler, IComponentHandler_iid> {
  public:
    tresult beginEdit(ParamID) override { return kResultOk; }
    tresult endEdit(ParamID) override { return kResultOk; }
    tresult performEdit(ParamID, ParamValue) override { return kResultOk; }
    tresult restartComponent(int32) override { return kResultOk; }
};
} // namespace vstview
