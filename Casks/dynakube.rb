cask "dynakube" do
  arch arm: "arm64", intel: "x86_64"

  version "0.6.8"
  sha256 arm:   "bc7d4bc5fbd9480fa780b719f88b43fd2efe72a2f50efca3bb18d09efcb12160",
         intel: "b29cac1587b8c5273517dfe68d817f7a9a34880b9556bb144be964fa70d8eab0"

  url "https://github.com/vishal-9878/dynakube/releases/download/v#{version}/dynakube-#{version}-macos-#{arch}.pkg"
  name "DynaKube"
  desc "Agentless desktop app for Docker, PM2 and Kubernetes on many servers, over SSH"
  homepage "https://github.com/vishal-9878/dynakube"

  livecheck do
    url :url
    strategy :github_latest
  end

  pkg "dynakube-#{version}-macos-#{arch}.pkg"

  uninstall pkgutil: ["io.github.vishal-9878.dynakube", "io.github.vishal-9878.adheera", "io.github.vishal-9878.dctl"],
            delete:  [
              "/Applications/dynakube.app",
              "/usr/local/bin/dynakube",
              "/usr/local/bin/dynakube-ui",
              "/usr/local/lib/dynakube",
              "/Applications/adheera.app",
              "/usr/local/bin/adheera",
              "/usr/local/bin/adheera-ui",
              "/usr/local/lib/adheera",
              "/Applications/dctl.app",
              "/usr/local/bin/dctl",
              "/usr/local/bin/dctl-ui",
              "/usr/local/lib/dctl",
            ]

  zap trash: [
    "~/.cache/dynakube",
    "~/.config/dynakube",
    "~/.cache/adheera",
    "~/.config/adheera",
    "~/.cache/dctl",
    "~/.config/dctl",
  ]
end
