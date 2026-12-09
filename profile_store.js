export default function profileStore({data,setStateValue}) {
  const key = "study-helper.profile.v1";
  try {
    if (data.write) {
      localStorage.setItem(key, JSON.stringify(data.write.values));
      setStateValue("profile", {values:data.write.values, saved:data.write.id});
    } else {
      const values = JSON.parse(localStorage.getItem(key) || "{}");
      setStateValue("profile", {values, saved:null});
    }
  } catch (_) {
    setStateValue("profile", {values:{}, error:true});
  }
}
