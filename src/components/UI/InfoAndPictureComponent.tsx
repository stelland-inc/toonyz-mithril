"use client"

import { useState, useEffect, useRef, useCallback } from "react";
import { Webnovel, ImageOrVideo, Chapter } from "@/components/Types";
import { Skeleton, useMediaQuery } from "@mui/material";
import { Button } from "@/components/shadcnUI/Button";
import { AlertDialog, AlertDialogTrigger, AlertDialogContent, AlertDialogHeader, AlertDialogTitle, AlertDialogDescription, AlertDialogFooter } from "@/components/shadcnUI/AlertDialog";
import Image from "next/image";
import { phrase } from "@/utils/phrases";
import { useLanguage } from "@/contexts/LanguageContext";
import { VolumeOff, Volume2, Share, Copy, ChevronRight, Trash, PenLine, Eye, Loader2, Pause, Play, ChevronRightIcon, ChevronDownIcon } from "lucide-react"
import { DropdownMenu, DropdownMenuTrigger, DropdownMenuContent, DropdownMenuLabel, DropdownMenuSeparator } from "@/components/shadcnUI/DropdownMenu";
import Link from "next/link";
import OtherTranslateComponent from "@/components/OtherTranslateComponent";
import { MdStars } from "react-icons/md";
import DictionaryPhrase from "@/components/DictionaryPhrase";
import {
    TwitterShareButton,
    TwitterIcon,
    LinkedinShareButton,
    LinkedinIcon,
    TelegramShareButton,
    TelegramIcon,
    WhatsappShareButton,
    WhatsappIcon,
    PinterestShareButton,
    PinterestIcon,
} from "react-share";
import { getImageUrl, getVideoUrl } from "@/utils/urls";
import { createEmailHash } from '@/utils/cryptography'
import { useUser } from '@/contexts/UserContext';
import { TranslateWebnovelAllButton } from "@/components/TranslateWebnovelAllButton";
import { useToast } from "@/hooks/use-toast";
import { useCopyToClipboard } from "@/utils/copyToClipboard";
import { useCreateMedia } from "@/contexts/CreateMediaContext";
import { useAuth } from "@/contexts/AuthContext";
import { useRouter } from "next/navigation";
import NotEnoughStarsDialog from "@/components/UI/NotEnoughStarsDialog";
import ChapterPurchaseDialog from "@/components/UI/ChapterPurchaseDialog";
import { isPurchasedChapter, videoDisallowedForKorean, getAuthorDisplayName } from "@/utils/webnovelUtils";
import { koreanToEnglishAuthorName } from "@/utils/webnovelUtils";
import UploadNewChapterButton from "@/components/UI/UploadNewChapterButton";
import { cn } from '@/lib/utils';
import ActiveUserAvatar from "@/components/UI/ActiveUserAvatar";
import { Dialog, DialogContent, DialogHeader, DialogTitle, DialogDescription, DialogFooter, DialogTrigger, DialogClose } from "@/components/shadcnUI/Dialog";
import { Textarea } from "../shadcnUI/Textarea";
import NotEnoughTicketsDialog from "./NotEnoughTicketsDialog";

interface InfoAndPictureProps {
    content: Webnovel;
    coverArt: string;
    children?: React.ReactNode;
    onNewChapter?: () => void;
    onDelete?: () => void;
    relatedContent?: Webnovel[];
    loadingDelete: boolean;
}

export default function InfoAndPictureComponent({
    content,
    coverArt,
    onNewChapter,
    onDelete,
    relatedContent,
    loadingDelete
}: InfoAndPictureProps) {
    const { language, dictionary } = useLanguage();
    const [isShareDropdownOpen, setIsShareDropdownOpen] = useState(false);
    const shareDropdownRef = useRef<HTMLDivElement>(null);
    const [currentPageUrl, setCurrentPageUrl] = useState('');
    const [tags, setTags] = useState([]);
    const { id, email, stars, tickets, setInvokeCheckUser, purchased_webnovel_chapters, english_stars } = useUser();
    const [showDeleteModal, setShowDeleteModal] = useState(false);
    const copyToClipboard = useCopyToClipboard();
    const { setOpenDialog, setIsLoading, setChapterId, loadingVideoGeneration, generateTrailer } = useCreateMedia();
    const { toast } = useToast();
    const [videoExists, setVideoExists] = useState(false);
    const [isMuted, setIsMuted] = useState(true);
    const [isPlaying, setIsPlaying] = useState(true);
    const [showPurchaseModal, setShowPurchaseModal] = useState(false);
    const [showNotEnoughStarsModal, setShowNotEnoughStarsModal] = useState(false);
    const { isLoggedIn } = useAuth();
    const router = useRouter();
    const videoRef = useRef<HTMLVideoElement>(null);
    const showPlayButtonRef = useRef(false);
    const [createMediaPrice, setCreateMediaPrice] = useState(0);
    const [imageSrc, setImageSrc] = useState<string | null>(null)
    const [videoSrc, setVideoSrc] = useState<string | null>(null)
    const isMobile = useMediaQuery("(max-width: 768px)")
    const { nickname } = useUser();
    const [isDescriptionExpanded, setIsDescriptionExpanded] = useState(false);
    const [isCoverArtDialogOpen, setIsCoverArtDialogOpen] = useState(false);
    const [showNotEnoughTicketsModal, setShowNotEnoughTicketsModal] = useState(false);

    useEffect(() => {
        const imageSrc = getImageUrl(content.cover_art) // this one always exists
        setImageSrc(imageSrc)
        if (language === "en") {
            if (content.en_cover_art) {
                const imageSrc = getImageUrl(content.en_cover_art)
                setVideoSrc(null)
                setImageSrc(imageSrc)
            }
            if (content.en_video_cover) {
                const videoSrc = getVideoUrl(content.en_video_cover)
                setVideoSrc(videoSrc)
            }
        } else {
            if (content.video_cover) {
                const videoSrc = getVideoUrl(content.video_cover)
                setVideoSrc(videoSrc)
            } else {
                const imageSrc = getImageUrl(content.cover_art) // this one always exists
                setVideoSrc(null)
                setImageSrc(imageSrc)
            }
        }
    }, [language])

    useEffect(() => {
        if (videoSrc) {
            setVideoExists(true)
        } else {
            setVideoExists(false)
        }
    }, [videoSrc])

    const view_profile_href = content.premium
        ? `/view_author/${content.author.id}`
        : `/view_profile/${content.user.id}`;

    const handleMouseEnter = useCallback(() => {
        showPlayButtonRef.current = true;
    }, []);

    const handleMouseLeave = useCallback(() => {
        showPlayButtonRef.current = false;
    }, []);

    const handleTogglePlayVideo = useCallback(() => {
        if (videoRef.current) {
            if (isPlaying) {
                videoRef.current.pause();
            } else {
                videoRef.current.play();
            }
            setIsPlaying(prev => !prev);
        }
    }, [isPlaying]);

    const handleToggleMute = useCallback(() => {
        if (videoRef.current) {
            setIsMuted(prev => !prev);
        }
    }, []);


    const handleChapterPurchase = async (chapter: Chapter) => {
        if (!chapter) return;
        if (!isLoggedIn) {
            router.push("/signin");
        }
        else {
            setShowPurchaseModal(false);
            const price = language === "ko" ? content.price_korean : content.price_english;
            if (stars < price!) {
                setShowNotEnoughStarsModal(true);
                return;
            }
            const response = await fetch(`/api/purchase_chapter`, {
                method: 'POST',
                body: JSON.stringify({
                    chapter_id: chapter.id,
                    price: price,
                    language: language
                })
            });
            // TODO: tell user if there's not enough stars
            if (!response.ok) {
                console.error('Failed to purchase chapter');
                toast({
                    title: "Failed to purchase chapter",
                    description: "Please try again",
                    variant: "destructive"
                })
            } else {
                const data = await response.json();
                if (data.success) {
                    setInvokeCheckUser(prev => !prev);
                    router.push(`/view_webnovels/${content.id}/chapter_view/${chapter.id}`);
                } else {
                    toast({
                        title: "Failed to purchase chapter",
                        description: data.message,
                        variant: "destructive"
                    })
                }
            }
        }
    }


    // useEffect(() => {
    //     async function checkCoverArtType() {
    //         try {
    //             const response = await fetch(`/api/check_if_video_exists?url=${coverArt}`);
    //             const data = await response.json();
    //             setVideoExists(data.videoExists);
    //         } catch (error) {
    //             console.error('Error fetching coverArt:', error);
    //         }
    //     }

    //     if (coverArt) {
    //         checkCoverArtType();
    //     }
    // }, [coverArt]);

    useEffect(() => {
        if (window !== undefined) {
            setCurrentPageUrl(window.location.href);
        }
        if(content.chapters) setChapterId(content.chapters[0]?.id.toString());
    }, []);

    useEffect(() => {
        if (content.tags) {
            const tagsJSON = JSON.parse(content.tags);
            setTags(tagsJSON);
        }
    }, [content?.tags]);

    const toggleShareDropdown = (e: React.MouseEvent<HTMLAnchorElement>) => {
        e.preventDefault();
        setIsShareDropdownOpen(prev => !prev);
    }

    useEffect(() => {
        const handleClickOutside = (event: MouseEvent) => {
            if (shareDropdownRef.current && !shareDropdownRef.current.contains(event.target as Node)) {
                setIsShareDropdownOpen(false);
            }
        };

        document.addEventListener('mousedown', handleClickOutside);
        return () => document.removeEventListener('mousedown', handleClickOutside);
    }, []);


    const isAuthor = (): boolean => {
        return id === content.user.id.toString()
    };

    const isJongmin = () => {
        const userEmailHash = createEmailHash(email);
        const jongminEmailHash = createEmailHash("jongminbaek@stelland.io")
        return userEmailHash == jongminEmailHash
    }

    const handleGenerateTrailer = () => {
        if (tickets < 2) {
            setCreateMediaPrice(2)
            setShowNotEnoughTicketsModal(true);
            return;
        }
        setOpenDialog(true);
        generateTrailer(content.chapters.map(chapter => chapter.id));
    }

    // TODO: refactor this function as it's copied from FloatingMenuComponent
    return (
        <div className="relative md:h-screen w-full h-full top-0 flex-shrink-0
                        bg-gradient-to-b from-transparent to-transparent 
                        justify-start self-start rounded-xl mx-auto ">
            {/* Blurred background */}
            <div
                className="absolute inset-0 bg-cover bg-center opacity-10 rounded-xl md:h-screen h-full"
                style={{
                    backgroundImage: `url(${getImageUrl(coverArt)})`,
                    backgroundSize: 'cover',
                    backgroundPosition: 'center'
                }}
            />
            {/* Gradient overlay */}
            <div className="absolute inset-0 bg-gradient-to-b from-transparent to-white dark:to-black/80 rounded-xl" />

            {/* Content */}
            <div className="relative z-10 flex md:flex-row flex-col space-y-1 w-full md:h-screen rounded-xl">
                <div className="flex flex-col space-y-2 ">
                    <div className="md:px-4 md:p-2 px-4">
                        {/* Cover Image */}
                        <div className="min-w-[300px] h-[550px] w-full rounded-xl mx-auto md:pt-1 pt-0">
                            <div className="relative w-full h-full max-w-[350px] mx-auto min-h-[550px] rounded-xl">
                                {coverArt ?
                                    !videoExists || (videoDisallowedForKorean.includes(content.id) && language === "ko") ?
                                        <>
                                            <Dialog open={isCoverArtDialogOpen} onOpenChange={setIsCoverArtDialogOpen}>
                                                <DialogTrigger asChild>
                                                    <Button variant='link' className="!no-underline cursor-zoom-in" onClick={() => setIsCoverArtDialogOpen(true)}>
                                                        <Image
                                                            src={imageSrc || ""}
                                                            alt={content.title}
                                                            fill
                                                            sizes="(max-width: 768px) 100vw, 300px"
                                                            className="object-cover rounded-xl"
                                                            placeholder="blur"
                                                            blurDataURL="data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAoAAAAKCAYAAACNMs+9AAAAFklEQVR42mN8//HLfwYiAOOoQvoqBABbWyZJf74GZgAAAABJRU5ErkJggg=="
                                                        />
                                                        {content.is_adult_material && (
                                                            <>
                                                                {language === "ko" ? (
                                                                    <span className="z-[999] inline-flex absolute top-2 left-2 w-fit px-2 py-1 rounded-full bg-white border border-red-600 text-black text-center justify-center items-center font-bold text-base">
                                                                        19
                                                                    </span>
                                                                ) : (
                                                                    <span className="z-[999] inline-flex absolute top-2 left-2 w-fit px-2 py-1 rounded-sm bg-red-600 text-white text-center justify-center items-center text-base">
                                                                        Mature
                                                                    </span>
                                                                )}
                                                            </>
                                                        )}
                                                    </Button>
                                                </DialogTrigger>
                                                <DialogContent className="border-none shadow-none z-[9999] w-full md:h-auto h-full flex items-center justify-center" showCloseButton={true} closeOnOutsideClick={true}>
                                                    <div className="relative w-full max-w-[400px] max-h-[80vh] aspect-[2/3]">
                                                        <Image
                                                            src={imageSrc || ""}
                                                            alt={content.title}
                                                            fill
                                                            className="object-cover rounded-xl"
                                                            placeholder="blur"
                                                            blurDataURL="data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAoAAAAKCAYAAACNMs+9AAAAFklEQVR42mN8//HLfwYiAOOoQvoqBABbWyZJf74GZgAAAABJRU5ErkJggg=="
                                                        />
                                                    </div>
                                                </DialogContent>
                                            </Dialog>
                                        </>
                                        :
                                        <div>
                                            <div className="relative">
                                                <video
                                                    ref={videoRef}
                                                    src={videoSrc || ""}
                                                    autoPlay
                                                    onMouseEnter={handleMouseEnter}
                                                    onMouseLeave={handleMouseLeave}
                                                    onClick={handleTogglePlayVideo}
                                                    style={{ width: '450px', height: '550px', objectPosition: 'center bottom' }}
                                                    className="object-cover rounded-xl"
                                                    muted={isMuted}
                                                    playsInline
                                                    loop
                                                />
                                                <button
                                                    className={`absolute top-1/2 left-1/2 transform -translate-x-1/2 -translate-y-1/2 ${showPlayButtonRef.current ? 'block' : 'hidden'}`}
                                                    onClick={handleTogglePlayVideo}
                                                >
                                                    {isPlaying ? <Pause size={20} /> : <Play size={20} />}
                                                </button>
                                            </div>
                                            <button onClick={handleToggleMute} className="mute-button absolute bottom-2 right-2">
                                                {isMuted ? <VolumeOff size={20} /> : <Volume2 size={20} />}
                                            </button>
                                        </div>
                                    :
                                    <Skeleton variant="rectangular" width="100%" height="100%" />
                                }
                            </div>
                        </div>

                        {/* Content Info */}
                        <div className="flex flex-col items-center py-10">
                            <OtherTranslateComponent
                                element={content}
                                content={content.title}
                                elementId={content.id.toString()}
                                elementType="webnovel"
                                elementSubtype="title"
                                classParams="text-2xl font-bold self-center text-center"
                            />

                            {/* TEMPORARY FIX WHILE I PUT AUTHOR'S ENGLISH NAME IN THE DB IN A SANE WAY.*/}
                            <p className="text-center">
                                <Link href={view_profile_href}>
                                    {getAuthorDisplayName(content, language)}
                                </Link>
                            </p>

                            {content.publisher &&
                                <p className="text-center">
                                    {language == 'ko' ?
                                        content.publisher.name_korean
                                        :
                                        content.publisher.name_english
                                    }
                                </p>
                            }

                            {/* Genre and Type */}
                            <ul className="flex flex-row justify-center items-center">
                                {content.genre && (
                                    <li className="text-sm text-gray-500 flex items-center">
                                        <DictionaryPhrase phraseVar={content.genre.toLowerCase()} />
                                        <span className="mx-1 w-1 h-1 bg-gray-400 rounded-full" />
                                    </li>
                                )}
                                <li className="text-sm text-gray-500">
                                    {content.premium ? phrase(dictionary, "premium", language) : phrase(dictionary, "free", language)}
                                </li>
                            </ul>

                            {/* miscellanous */}
                            <div className="flex flex-row space-x-2 text-sm">
                                <div className='flex flex-row gap-1 items-center text-[11px] text-gray-500 dark:text-white '>
                                    {/* heart icon - gray #6B7280 */}
                                    <svg width="10" height="9" viewBox="0 0 10 9" fill="none" xmlns="http://www.w3.org/2000/svg" className="text-[#DE2B74] dark:text-[#DE2B74]">
                                        <path d="M8.48546 5.591C9.18401 4.9092 9.98235 4.03259 9.98235 2.96119C10.0521 2.36601 9.91388 1.76527 9.5901 1.25634C9.26632 0.747404 8.77594 0.360097 8.19844 0.157182C7.62094 -0.0457339 6.99015 -0.0523672 6.40831 0.138357C5.82646 0.32908 5.32765 0.705985 4.99271 1.20799C4.63648 0.744933 4.13753 0.405536 3.56912 0.239623C3.0007 0.0737095 2.39277 0.0900199 1.83455 0.286159C1.27634 0.482299 0.797245 0.847936 0.467611 1.32939C0.137977 1.81085 -0.0248358 2.38277 0.00307225 2.96119C0.00307225 4.12999 0.801414 4.9092 1.49996 5.6884L4.99271 9L8.48546 5.591Z"
                                            fill="#DE2B74" />
                                    </svg>
                                    {content.upvotes}
                                </div>
                            </div>

                            <div className="mt-2">
                                {/* Description */}
                                <div className={cn("text-sm text-gray-800 dark:text-white", {
                                    "line-clamp-3": !isDescriptionExpanded,
                                })}>
                                    <OtherTranslateComponent
                                        element={content}
                                        content={content.description}
                                        elementId={content.id.toString()}
                                        elementType="webnovel"
                                        elementSubtype="description"
                                        classParams="text-sm"
                                    />
                                </div>
                                {content.description.length > 100 && (
                                    <Button
                                        variant="link"
                                        className="text-sm text-gray-800 dark:text-white p-0 !no-underline flex items-center gap-1"
                                        onClick={(e) => {
                                            e.preventDefault();
                                            setIsDescriptionExpanded(!isDescriptionExpanded);
                                        }}>
                                        <ChevronDownIcon size={16} className={`transition-transform ${isDescriptionExpanded ? 'rotate-180' : ''}`} />
                                        {isDescriptionExpanded ? phrase(dictionary, "showLess", language) : phrase(dictionary, "readMore", language)}
                                    </Button>
                                )}
                            </div>
                            {/* Action Buttons */}
                            <div className="flex flex-col w-full">
                                <div className="flex flex-row gap-2 py-5 w-full">
                                    {/* Read Button */}
                                    <Button
                                        variant="default"
                                        className="w-full bg-[#DE2B74] hover:bg-[#DE2B74]/80 text-white"
                                        onClick={() => {
                                            if (!content.chapters || content.chapters_length === 0) {
                                                return;
                                            }
                                            // 2. Create a sorted copy of the chapters array.
                                            //    Replace 'chapter_number' with the actual property you use for ordering (e.g., 'id').
                                            const sortedChapters = [...content.chapters].sort((a, b) => a.id - b.id);

                                            // 3. The first chapter is now the first element of the sorted array.
                                            const firstChapter = sortedChapters[0];

                                            if (!firstChapter) return;

                                            const hasPurchased = isPurchasedChapter(purchased_webnovel_chapters, firstChapter.id, language);
                                            if (content.premium && !firstChapter.free && !hasPurchased) {
                                                setShowPurchaseModal(true);
                                            } else {
                                                router.push(`/view_webnovels/${content.id}/chapter_view/${firstChapter.id}`);
                                            }
                                        }}
                                    >
                                        {phrase(dictionary, "start_to_read_episode_1", language)}
                                    </Button>

                                    {/* Share Button and Dropdown */}
                                    <div className="relative">
                                        <DropdownMenu>
                                            <DropdownMenuTrigger asChild>
                                                <Button
                                                    size="icon"
                                                    className="z-[99] flex-shrink-0  bg-[#DE2B74] hover:bg-[#DE2B74]/80 text-white dark:text-white rounded-md flex items-center justify-center group"
                                                    onClick={(e) => e.stopPropagation()}>

                                                    <Share size={20} className="text-white group-hover:text-white" />
                                                </Button>
                                            </DropdownMenuTrigger>
                                            <DropdownMenuContent className="flex flex-col justify-center items-center">
                                                <DropdownMenuLabel>{phrase(dictionary, "shareThisWebnovel", language)}</DropdownMenuLabel>
                                                <DropdownMenuSeparator />
                                                <div className="flex flex-col items-center gap-2">
                                                    <div className="flex flex-row gap-2">
                                                        <TwitterShareButton url={currentPageUrl}>
                                                            <TwitterIcon size={22} round={true} />
                                                        </TwitterShareButton>
                                                        <WhatsappShareButton url={currentPageUrl}>
                                                            <WhatsappIcon size={22} round={true} />
                                                        </WhatsappShareButton>
                                                        <TelegramShareButton url={currentPageUrl}>
                                                            <TelegramIcon size={22} round={true} />
                                                        </TelegramShareButton>
                                                        <PinterestShareButton url={currentPageUrl} media={getImageUrl(content.cover_art)}>
                                                            <PinterestIcon size={22} round={true} />
                                                        </PinterestShareButton>
                                                        <LinkedinShareButton url={currentPageUrl}>
                                                            <LinkedinIcon size={22} round={true} />
                                                        </LinkedinShareButton>
                                                    </div>
                                                    <div className='flex flex-row gap-2 text-center px-1'>
                                                        <p className="text-[10px] self-center text-gray-500">{currentPageUrl}</p>
                                                        <Button
                                                            onClick={() => copyToClipboard(currentPageUrl.toString())}
                                                            variant="link"
                                                            size='icon'
                                                            className="!no-underline p-0"
                                                        >
                                                            <span className="sr-only">Copy</span>
                                                            <Copy size={10} />
                                                        </Button>
                                                    </div>
                                                </div>
                                            </DropdownMenuContent>
                                        </DropdownMenu>
                                    </div>
                                </div>
                                {content.okay_to_create_videos &&
                                content.user.id == Number(id) && // only author of the webnovel can create videos. it's user, not author (author is for premium)
                                    <div className="pb-5 w-full">
                                        <Button
                                            variant="default"
                                            className="w-full bg-[#DE2B74] hover:bg-[#DE2B74]/80 text-white"
                                            disabled={loadingVideoGeneration}
                                            onClick={handleGenerateTrailer}
                                        >
                                            <p>
                                                {loadingVideoGeneration ? <Loader2 className="h-24 w-24 animate-spin text-pink-600" /> : phrase(dictionary, "createVideo", language)}
                                            </p>
                                        </Button>
                                    </div>
                                }
                                {isJongmin() &&
                                    <div className="pb-5 w-full">
                                        <TranslateWebnovelAllButton language={language} webnovel={content as Webnovel} />
                                    </div>
                                }
                                {/* Delete & Write a chapter button */}
                                {(isAuthor() || isJongmin()) &&
                                    <>
                                        <div className='flex flex-col gap-5 w-full justify-center items-center pb-5'>
                                            <UploadNewChapterButton onNewChapter={onNewChapter} />
                                            <Button
                                                color='gray'
                                                variant='outline'
                                                onClick={() => setShowDeleteModal(true)}
                                                className='w-full flex-1 flex items-center justify-center hover:border-[#DB2777] text-black dark:text-white hover:text-[#DB2777]'
                                            >
                                                <span className='inline-flex gap-2 items-center text-black dark:text-white  hover:text-[#DB2777]'>
                                                    <Trash className='hover:text-[#DB2777]' size={18} />{phrase(dictionary, "deleteWebnovel", language)}
                                                </span>
                                            </Button>
                                        </div>
                                        <AlertDialog open={showDeleteModal} onOpenChange={setShowDeleteModal}>
                                            <AlertDialogContent className="z-[2500] !gap-0 !p-0 overflow-hidden bg-white dark:bg-[#211F21] border-none shadow-none text-md">
                                                <AlertDialogHeader className='text-md p-4'>
                                                    <AlertDialogTitle className="text-md font-bold text-black dark:text-white">
                                                        <p>{phrase(dictionary, "deleteWebnovelConfirm", language)}</p>
                                                    </AlertDialogTitle>
                                                </AlertDialogHeader>
                                                <AlertDialogFooter className='flex flex-row !space-x-0 !p-0 !flex-grow-0 !flex-shrink-0 self-end text-md'>
                                                    <Button
                                                        onClick={onDelete}
                                                        disabled={loadingDelete}
                                                        className={cn("!rounded-none w-full py-6 text-md font-medium bg-[#DE2B74] hover:bg-[#DE2B74] text-white")}
                                                    >
                                                        {loadingDelete ? <Loader2 className="h-24 w-24 animate-spin text-pink-600" /> : phrase(dictionary, "yes", language)}
                                                    </Button>
                                                    <Button
                                                        onClick={() => setShowDeleteModal(false)}
                                                        className={cn("!rounded-none w-full py-6 text-md font-medium bg-[#b8c1d1] hover:bg-[#a9b2c2] text-white")}

                                                    >
                                                        {phrase(dictionary, "no", language)}
                                                    </Button>
                                                </AlertDialogFooter>
                                            </AlertDialogContent>
                                        </AlertDialog>
                                    </>
                                }
                            </div>

                            <div className="flex flex-col w-full md:max-w-[350px] min-w-[300px] flex-shrink-0 flex-grow-0 py-4">
                                <div className="flex flex-col gap-4 justify-center items-center w-full">
                                    <div className="flex flex-col gap-2 items-center justify-center w-full">
                                        {/* const view_profile_href = content.user.email_hash == content.author.email_hash ? */}
                                        <ActiveUserAvatar user={content.user} author={content.premium ? content.author : content.user} language={language} webnovel={content} />
                                        <div className="flex flex-col gap-2 pb-4">
                                            <Link href={view_profile_href} className="md:text-xl text-md font-bold text-center">
                                                {getAuthorDisplayName(content, language)}
                                            </Link>

                                            <p className="text-sm text-gray-500 text-center">
                                                {content.user.bio}
                                            </p>
                                        </div>

                                        <div className="flex flex-col gap-4 justify-center items-center w-full ">
                                            {isAuthor() ? <></> :
                                                <Button
                                                    variant="default"
                                                    className="w-full mx-auto bg-[#DE2B74] hover:bg-[#DE2B74]/80 text-white"
                                                    onClick={() => {
                                                        // setTabValue('3')
                                                    }}
                                                >
                                                    <Link href={view_profile_href}>
                                                        {phrase(dictionary, "viewProfile", language)}
                                                    </Link>
                                                </Button>
                                            }

                                            <div className="flex flex-col gap-2 flex-shrink-0 flex-grow-0 w-full">
                                                {id !== content.user.id.toString() ? (
                                                    <Button
                                                        variant='outline'
                                                        className="w-full flex-1 flex items-center justify-center hover:border-[#DB2777] text-black dark:text-white hover:text-[#DB2777]">
                                                        <Link href="/stars">
                                                            <span className="text-sm flex flex-row items-center gap-2">
                                                                <Image
                                                                    src="/images/M_logo.png"
                                                                    alt="Toonyz Logo"
                                                                    width={0}
                                                                    height={0}
                                                                    sizes="100vh"
                                                                    style={{
                                                                        height: '20px',
                                                                        width: '20px',
                                                                        padding: '2px',
                                                                        justifyContent: 'center',
                                                                        alignSelf: 'center',
                                                                        borderRadius: '25%',
                                                                        border: '1px solid #eee',
                                                                        backgroundColor: 'white'
                                                                    }}
                                                                />
                                                                {isMobile ? `${phrase(dictionary, "buy_more_stars_mobile", language)}`
                                                                    : `${phrase(dictionary, "buy_more_stars", language)}`}
                                                            </span>
                                                        </Link>
                                                    </Button>
                                                ) : (
                                                    content.chapters_length >= 1 && id === content.user.id.toString() ? (
                                                        <Button
                                                            variant='outline'
                                                            onClick={onNewChapter}
                                                            className="w-full flex items-center justify-center hover:border-[#DB2777] text-black dark:text-white hover:text-[#DB2777]">
                                                            <span className="text-sm flex flex-row items-center gap-2">
                                                                <PenLine className='' size={18} />
                                                                {!isMobile ? language === "ko" ? <>{nickname}님, {phrase(dictionary, "writeNewChapterToday", language)}</>
                                                                    : <>Hi, {nickname}! {phrase(dictionary, "writeNewChapterToday", language)} </>
                                                                    : <>{phrase(dictionary, "writeNewChapterToday_mobile", language)}</>}

                                                            </span>
                                                            <ChevronRightIcon size={16} className="text-black dark:text-white" />
                                                        </Button>
                                                    ) : (
                                                        <></>
                                                    )
                                                )}
                                            </div>
                                        </div>
                                    </div>

                                </div>
                            </div>

                            {/* Purchase Modal */}
                            {content.chapters && <ChapterPurchaseDialog
                                showPurchaseModal={showPurchaseModal}
                                setShowPurchaseModal={setShowPurchaseModal}
                                handleChapterPurchase={handleChapterPurchase}
                                content={content}
                                stars={stars}
                                english_stars={english_stars}
                                chapter={content.chapters[0]}
                            />}
                            {/* Not Enough Stars Modal */}
                            <NotEnoughStarsDialog showNotEnoughStarsModal={showNotEnoughStarsModal} setShowNotEnoughStarsModal={setShowNotEnoughStarsModal} stars={stars} english_stars={english_stars} content={content} createMediaPrice={createMediaPrice} />
                            <NotEnoughTicketsDialog showNotEnoughTicketsModal={showNotEnoughTicketsModal} setShowNotEnoughTicketsModal={setShowNotEnoughTicketsModal} tickets={tickets} content={content} createMediaPrice={createMediaPrice} />
                        </div>
                    </div>
                </div>
            </div>
        </div>
    );
}